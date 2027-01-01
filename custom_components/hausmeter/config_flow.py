"""Einrichtungsdialog der HausMeter-Integration.

Wege in den Dialog:
- Entdeckung per Zeroconf (`_hausmeter._tcp`) → Passwort → fertig.
- „Integration hinzufügen“: Der Dialog sucht selbst im Netz und bietet die
  gefundenen Geräte an. Nötig, weil Home Assistant direkt nach der
  Installation, vor dem ersten Neustart, noch nicht nach ihnen sucht.
- Manuell (IP-Adresse), wenn die Suche nichts findet (kein mDNS).
- Reauth, wenn das Gerät den Lese-Schlüssel ablehnt (401).
- Rekonfiguration (neue Adresse).

In allen Fällen fragt der Dialog nur das Geräte-Passwort ab, legt damit einen
eigenen, benannten Lese-Schlüssel an (das Gerät erzeugt ihn) und speichert nur
diesen. Schlüssel anderer Nutzer des Geräts bleiben unberührt.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import aiohttp
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import voluptuous as vol

from .api import (
    CannotConnect,
    DeviceIdentity,
    DeviceNotSetUp,
    HausMeterClient,
    HausMeterError,
    InvalidPassword,
    InvalidReadKey,
    NotAHausMeter,
    ReadKey,
    ReadKeysFull,
    ReadKeysUnsupported,
    TooManyAttempts,
)
from .const import (
    CLOUD_ENABLED,
    CONF_DEVICE_TYPE,
    CONF_READ_KEY,
    CONF_READ_KEY_ID,
    CONF_SERIAL,
    DEFAULT_PORT,
    DOMAIN,
    ISSUE_UNSUPPORTED_API,
    READ_KEY_LABEL,
    READ_KEY_LABEL_MAX,
    SUPPORTED_API,
    device_unique_id,
    issue_id,
)
from .discovery import async_announce_devices, async_search_devices

_LOGGER = logging.getLogger(__name__)

# Auswahl „Adresse von Hand eingeben“ in der Geräteliste.
MANUAL = "manual"

PASSWORD_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        )
    }
)


def _host_schema(default: str | None = None) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_HOST, **({"default": default} if default else {})
            ): TextSelector()
        }
    )


def _discovered_unique_id(info: ZeroconfServiceInfo) -> str | None:
    """Geräte-Kennung aus den TXT-Einträgen; None, wenn sie fehlen."""
    device_type, serial = info.properties.get("type"), info.properties.get("serial")
    return device_unique_id(device_type, serial) if device_type and serial else None


def _instance_name(info: ZeroconfServiceInfo) -> str:
    """Name, unter dem sich das Gerät im Netz meldet."""
    instance = info.name.removesuffix(f".{info.type}")
    return instance or info.properties.get("product") or "HausMeter"


def _update_api_issue(hass: HomeAssistant, entry: ConfigEntry, api: str) -> None:
    """Reparaturhinweis, wenn ein eingerichtetes Gerät eine neuere API meldet.

    Nach einem Firmware-Update kann das Gerät eine neue Hauptversion der
    Schnittstelle sprechen; dann muss die Integration aktualisiert werden.
    """
    issue = issue_id(ISSUE_UNSUPPORTED_API, entry.entry_id)
    if api == SUPPORTED_API:
        ir.async_delete_issue(hass, DOMAIN, issue)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_UNSUPPORTED_API,
        translation_placeholders={"name": entry.title, "api": api},
    )


class HausMeterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Einrichtungsdialog für HausMeter-Geräte."""

    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        """Lege den Zustand des Dialogs an."""
        self._host: str | None = None
        self._port: int = DEFAULT_PORT
        self._device_type: str | None = None
        self._serial: str | None = None
        self._name: str | None = None
        # Nur im Speicher, solange der Dialog läuft; nie im Eintrag.
        self._old_key_id: str | None = None
        self._password_step = "credentials"
        self._found: dict[str, ZeroconfServiceInfo] = {}
        self._session: aiohttp.ClientSession | None = None

    def _client(self, read_key: str | None = None) -> HausMeterClient:
        assert self._host is not None
        # Eigene Sitzung ohne Cookie-Speicher: Das Cookie der Anmeldung darf nicht
        # in der Sitzung landen, die sich alle Integrationen teilen.
        if self._session is None:
            self._session = async_create_clientsession(
                self.hass, auto_cleanup=False, cookie_jar=aiohttp.DummyCookieJar()
            )
        return HausMeterClient(self._session, self._host, self._port, read_key)

    @callback
    def async_remove(self) -> None:
        """Gib die Sitzung frei, wenn der Dialog endet oder abgebrochen wird."""
        if self._session is not None:
            self._session.detach()
            self._session = None

    @property
    def _placeholders(self) -> dict[str, str]:
        return {"name": self._name or "HausMeter", "host": self._host or ""}

    # ------------------------------------------------------------------
    # Einstieg
    # ------------------------------------------------------------------

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Einstieg über „Integration hinzufügen“."""
        if CLOUD_ENABLED:
            return self.async_show_menu(step_id="user", menu_options=["local", "cloud"])
        return await self.async_step_local()

    async def async_step_local(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Lokaler Weg: Geräte im Netz suchen."""
        devices = await async_search_devices(self.hass)
        async_announce_devices(self.hass, devices)
        configured = self._async_current_ids(include_ignore=False)
        self._found = {
            unique_id: info
            for info in devices
            if (unique_id := _discovered_unique_id(info))
            and unique_id not in configured
        }
        if self._found:
            return await self.async_step_pick_device()
        return await self.async_step_not_found()

    async def async_step_not_found(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Nichts Neues gefunden: erneut suchen oder Adresse eingeben."""
        return self.async_show_menu(
            step_id="not_found", menu_options=["local", "address"]
        )

    async def async_step_pick_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Gefundenes Gerät auswählen."""
        if user_input is not None:
            if user_input[CONF_DEVICE] == MANUAL:
                return await self.async_step_address()
            return await self._async_use_discovered(
                self._found[user_input[CONF_DEVICE]], raise_on_progress=False
            )
        options = [
            SelectOptionDict(
                value=unique_id, label=f"{_instance_name(info)} ({info.host})"
            )
            for unique_id, info in self._found.items()
        ]
        options.append(SelectOptionDict(value=MANUAL, label=MANUAL))
        return self.async_show_form(
            step_id="pick_device",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_DEVICE, default=next(iter(self._found))
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.LIST,
                            translation_key=CONF_DEVICE,
                        )
                    )
                }
            ),
        )

    async def async_step_address(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Adresse des Geräts von Hand eingeben."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._host = user_input[CONF_HOST].strip()
            self._port = DEFAULT_PORT
            identity, error = await self._async_fetch_identity()
            if error:
                errors["base"] = error
            else:
                assert identity is not None
                if not identity.device_type or not identity.serial:
                    return self.async_abort(reason="firmware_too_old")
                # Dasselbe Gerät darf zugleich unter „Entdeckt“ stehen.
                await self.async_set_unique_id(
                    device_unique_id(identity.device_type, identity.serial),
                    raise_on_progress=False,
                )
                self._abort_if_unique_id_configured(
                    updates={CONF_HOST: self._host, CONF_PORT: self._port}
                )
                self._take_identity(identity)
                if identity.setup_required:
                    errors["base"] = "device_not_set_up"
                else:
                    return await self.async_step_credentials()

        return self.async_show_form(
            step_id="address",
            data_schema=self.add_suggested_values_to_schema(
                _host_schema(), user_input or {}
            ),
            errors=errors,
        )

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Gerät im Netz entdeckt."""
        return await self._async_use_discovered(discovery_info, raise_on_progress=True)

    async def _async_use_discovered(
        self, discovery_info: ZeroconfServiceInfo, *, raise_on_progress: bool
    ) -> ConfigFlowResult:
        """Übernimm ein Gerät aus der Entdeckung oder aus der Auswahl."""
        props = discovery_info.properties
        device_type = props.get("type")
        serial = props.get("serial")
        if not device_type or not serial:
            return self.async_abort(reason="invalid_discovery_info")

        self._host = discovery_info.host
        self._port = discovery_info.port or DEFAULT_PORT
        await self.async_set_unique_id(
            device_unique_id(device_type, serial), raise_on_progress=raise_on_progress
        )
        api = props.get("api", SUPPORTED_API)
        if entry := self.hass.config_entries.async_entry_for_domain_unique_id(
            DOMAIN, self.unique_id
        ):
            _update_api_issue(self.hass, entry, api)
        if api != SUPPORTED_API:
            return self.async_abort(reason="unsupported_api")
        # Bekanntes Gerät mit neuer IP: Adresse nachführen, sonst nichts tun.
        self._abort_if_unique_id_configured(
            updates={CONF_HOST: self._host, CONF_PORT: self._port}
        )

        self._device_type = device_type
        self._serial = serial
        self._name = _instance_name(discovery_info)
        self.context["title_placeholders"] = {"name": self._name}

        if props.get("setup") == "1":
            return await self.async_step_device_not_set_up()
        # Die Passwortabfrage ist zugleich die Bestätigung: Ein entdecktes Gerät
        # wird nie ohne Zutun des Nutzers eingerichtet.
        return await self.async_step_credentials()

    async def async_step_device_not_set_up(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Gerät hat noch kein Passwort: erst die Einrichtung am Gerät."""
        errors: dict[str, str] = {}
        if user_input is not None:
            identity, error = await self._async_fetch_identity()
            if error:
                errors["base"] = error
            elif identity is not None and identity.setup_required:
                errors["base"] = "device_not_set_up"
            else:
                return await self.async_step_credentials()
        return self.async_show_form(
            step_id="device_not_set_up",
            errors=errors,
            description_placeholders=self._placeholders,
        )

    # ------------------------------------------------------------------
    # Passwort → Lese-Schlüssel
    # ------------------------------------------------------------------

    async def async_step_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Geräte-Passwort abfragen."""
        self._password_step = "credentials"
        return await self._async_handle_password(user_input)

    async def _async_handle_password(
        self, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            result = await self._async_create_read_key(user_input[CONF_PASSWORD])
            if isinstance(result, str):
                if result in ("firmware_too_old", "device_not_set_up"):
                    return self.async_abort(reason=result)
                errors["base"] = result
            else:
                # Gegenprobe: liest das Gerät mit dem neuen Schlüssel?
                try:
                    await self._client(result.key).async_get_catalog()
                except HausMeterError:
                    return self.async_abort(reason="read_key_failed")
                return self._async_finish(result.key, result.id)

        return self.async_show_form(
            step_id=self._password_step,
            data_schema=PASSWORD_SCHEMA,
            errors=errors,
            description_placeholders=self._placeholders,
        )

    def _read_key_label(self) -> str:
        """Name des Schlüssels am Gerät, bei mehreren Instanzen unterscheidbar."""
        location = (self.hass.config.location_name or "").strip()
        if not location or location == "Home":
            return READ_KEY_LABEL
        return f"{READ_KEY_LABEL} {location}"[:READ_KEY_LABEL_MAX].rstrip()

    async def _async_create_read_key(self, password: str) -> ReadKey | str:
        """Anmelden, eigenen Schlüssel anlegen, alten eigenen widerrufen, abmelden.

        Gibt den neuen Schlüssel zurück oder den Fehlerschlüssel für den Dialog.
        """
        client = self._client()
        try:
            token = await client.async_login(password)
        except InvalidPassword:
            return "invalid_password"
        except TooManyAttempts:
            return "too_many_attempts"
        except CannotConnect:
            return "cannot_connect"
        except Exception:
            _LOGGER.exception("Unerwarteter Fehler bei der Anmeldung")
            return "unknown"
        try:
            read_key = await client.async_create_read_key(
                token, password, self._read_key_label()
            )
            if self._old_key_id and self._old_key_id != read_key.id:
                await client.async_delete_read_key(token, self._old_key_id)
        except InvalidPassword:
            return "invalid_password"
        except TooManyAttempts:
            return "too_many_attempts"
        except ReadKeysFull:
            return "read_keys_full"
        except ReadKeysUnsupported:
            return "firmware_too_old"
        except DeviceNotSetUp:
            return "device_not_set_up"
        except CannotConnect:
            return "cannot_connect"
        except Exception:
            _LOGGER.exception("Unerwarteter Fehler beim Anlegen des Lese-Schlüssels")
            return "unknown"
        finally:
            await client.async_logout(token)
        return read_key

    def _async_finish(self, read_key: str, key_id: str | None) -> ConfigFlowResult:
        key_data = {CONF_READ_KEY: read_key, CONF_READ_KEY_ID: key_id}
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data_updates=key_data
            )
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_reload_and_abort(
                self._get_reconfigure_entry(),
                data_updates={CONF_HOST: self._host, CONF_PORT: self._port} | key_data,
            )
        return self.async_create_entry(
            title=self._name or "HausMeter",
            data={
                CONF_HOST: self._host,
                CONF_PORT: self._port,
                CONF_DEVICE_TYPE: self._device_type,
                CONF_SERIAL: self._serial,
            }
            | key_data,
        )

    # ------------------------------------------------------------------
    # Reauth (Silber) und Rekonfiguration (Gold)
    # ------------------------------------------------------------------

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Das Gerät lehnt den Lese-Schlüssel ab."""
        self._host = entry_data[CONF_HOST]
        self._port = entry_data.get(CONF_PORT, DEFAULT_PORT)
        self._name = self._get_reauth_entry().title
        self._old_key_id = entry_data.get(CONF_READ_KEY_ID)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Passwort erneut abfragen und neuen Schlüssel anlegen."""
        self._password_step = "reauth_confirm"
        return await self._async_handle_password(user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Adresse eines eingerichteten Geräts ändern."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            self._host = user_input[CONF_HOST].strip()
            self._port = DEFAULT_PORT
            self._name = entry.title
            identity, error = await self._async_fetch_identity()
            if error:
                errors["base"] = error
            else:
                assert identity is not None
                if identity.device_type and identity.serial:
                    await self.async_set_unique_id(
                        device_unique_id(identity.device_type, identity.serial)
                    )
                    self._abort_if_unique_id_mismatch(reason="wrong_device")
                read_key = entry.data[CONF_READ_KEY]
                try:
                    await self._client(read_key).async_get_catalog()
                except InvalidReadKey:
                    self._old_key_id = entry.data.get(CONF_READ_KEY_ID)
                    return await self.async_step_credentials()
                except HausMeterError:
                    errors["base"] = "cannot_connect"
                else:
                    return self._async_finish(
                        read_key, entry.data.get(CONF_READ_KEY_ID)
                    )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_host_schema(entry.data[CONF_HOST]),
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Hilfen
    # ------------------------------------------------------------------

    async def _async_fetch_identity(self) -> tuple[DeviceIdentity | None, str | None]:
        try:
            return await self._client().async_get_identity(), None
        except CannotConnect:
            return None, "cannot_connect"
        except NotAHausMeter:
            return None, "not_hausmeter"

    def _take_identity(self, identity: DeviceIdentity) -> None:
        self._device_type = identity.device_type
        self._serial = identity.serial
        self._name = identity.name or identity.product or "HausMeter"
        self.context["title_placeholders"] = {"name": self._name}
