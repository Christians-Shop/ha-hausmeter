"""HausMeter: Strom- und Wärmezähler von Christians Technikshop lokal lesen."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import HausMeterClient, HausMeterError
from .const import (
    CONF_DEVICE_TYPE,
    CONF_READ_KEY,
    CONF_SERIAL,
    DEFAULT_PORT,
    DOMAIN,
    ISSUE_FIRMWARE_TOO_OLD,
    ISSUE_UNSUPPORTED_API,
    MAIN_CHANNEL,
    MANUFACTURER,
    issue_id,
)
from .coordinator import HausMeterConfigEntry, HausMeterCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: HausMeterConfigEntry) -> bool:
    """Gerät einrichten."""
    host = entry.data[CONF_HOST]
    port = entry.data.get(CONF_PORT, DEFAULT_PORT)
    client = HausMeterClient(
        async_get_clientsession(hass), host, port, entry.data[CONF_READ_KEY]
    )
    coordinator = HausMeterCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # Name, Modell und Firmware stehen ohne Anmeldung im 401 von /status.
    # Mit dem Lese-Schlüssel ist /status nicht erreichbar; schlägt die Abfrage
    # fehl, bleibt der bisherige Geräteeintrag stehen.
    model = sw_version = None
    try:
        identity = await client.async_get_identity()
    except HausMeterError as err:
        _LOGGER.debug("Geräteangaben nicht lesbar: %s", err)
    else:
        model = identity.product
        sw_version = identity.firmware
        _check_identity(
            hass, entry, has_ids=bool(identity.device_type and identity.serial)
        )

    assert entry.unique_id is not None
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.unique_id)},
        manufacturer=MANUFACTURER,
        name=entry.title,
        model=model,
        model_id=entry.data.get(CONF_DEVICE_TYPE),
        serial_number=entry.data.get(CONF_SERIAL),
        sw_version=sw_version,
        configuration_url=f"http://{host}"
        if port == DEFAULT_PORT
        else f"http://{host}:{port}",
    )
    coordinator.device_id = device.id

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _check_identity(
    hass: HomeAssistant, entry: HausMeterConfigEntry, *, has_ids: bool
) -> None:
    """Reparaturhinweis, wenn das Gerät seine Kennung nicht mehr meldet.

    Das passiert mit einer Firmware ohne Unterstützung für Home Assistant,
    etwa nach dem Zurückspielen einer alten Version. Das Lesen läuft mit dem
    Lese-Schlüssel weiter, aber das Gerät wird nicht mehr entdeckt (eine neue
    IP-Adresse wird nicht nachgeführt), und beim Ändern der Adresse lässt sich
    nicht prüfen, ob dort dasselbe Gerät antwortet.
    """
    issue = issue_id(ISSUE_FIRMWARE_TOO_OLD, entry.entry_id)
    if has_ids:
        ir.async_delete_issue(hass, DOMAIN, issue)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_FIRMWARE_TOO_OLD,
        translation_placeholders={
            "name": entry.title,
            "url": f"http://{entry.data[CONF_HOST]}",
        },
    )


async def async_unload_entry(hass: HomeAssistant, entry: HausMeterConfigEntry) -> bool:
    """Gerät entladen."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: HausMeterConfigEntry) -> None:
    """Eigenen Lese-Schlüssel am Gerät widerrufen, Reparaturhinweise entfernen.

    Ist das Gerät nicht erreichbar, bleibt der Schlüssel stehen; er lässt sich
    in der Web-Oberfläche des Lesekopfs widerrufen.
    """
    for kind in (ISSUE_FIRMWARE_TOO_OLD, ISSUE_UNSUPPORTED_API):
        ir.async_delete_issue(hass, DOMAIN, issue_id(kind, entry.entry_id))
    client = HausMeterClient(
        async_get_clientsession(hass),
        entry.data[CONF_HOST],
        entry.data.get(CONF_PORT, DEFAULT_PORT),
        entry.data[CONF_READ_KEY],
    )
    try:
        await client.async_revoke_own_read_key()
    except HausMeterError as err:
        _LOGGER.info(
            "Lese-Schlüssel von %s nicht widerrufen (%s); er bleibt am Gerät stehen",
            entry.title,
            err or type(err).__name__,
        )


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: HausMeterConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Ein Kindgerät darf gelöscht werden, wenn sein Kanal verschwunden ist.

    Automatisch entfernt die Integration keine Geräte: Nach einem Neustart
    des Lesekopfs ist der Katalog leer, bis Telegramme kommen, und ein
    abgezogener zweiter Zähler kann zurückkehren. Der Lesekopf selbst und
    Kanäle im aktuellen Katalog lassen sich nicht löschen.
    """
    coordinator = entry.runtime_data
    prefix = f"{entry.unique_id}_"
    for domain, identifier in device.identifiers:
        if domain != DOMAIN or not identifier.startswith(prefix):
            continue
        channel = identifier.removeprefix(prefix)
        if channel == MAIN_CHANNEL or coordinator.channel_in_catalog(channel):
            return False
        coordinator.forget_channel(channel)
        return True
    # Ohne Kanal-Kennung ist es der Lesekopf selbst.
    return False
