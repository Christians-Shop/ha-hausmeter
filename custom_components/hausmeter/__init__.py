"""HausMeter: Strom- und Wärmezähler von Christians Technikshop lokal lesen."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import HausMeterClient, HausMeterError
from .const import (
    CONF_DEVICE_TYPE,
    CONF_READ_KEY,
    CONF_SERIAL,
    DEFAULT_PORT,
    DOMAIN,
    MANUFACTURER,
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


async def async_unload_entry(hass: HomeAssistant, entry: HausMeterConfigEntry) -> bool:
    """Gerät entladen."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
