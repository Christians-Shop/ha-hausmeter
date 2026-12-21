"""Einrichtungsdialog der HausMeter-Integration.

Wege in den Dialog:
- Entdeckung per Zeroconf (`_hausmeter._tcp`) → Passwort → fertig.
- Manuell (IP-Adresse) für Home Assistant ohne mDNS.
- Reauth, wenn das Gerät den Lese-Schlüssel ablehnt (401).
- Rekonfiguration (neue Adresse).

In allen Fällen fragt der Dialog nur das Geräte-Passwort ab, legt damit einen
zufälligen Lese-Schlüssel an und speichert nur diesen.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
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
    TooManyAttempts,
    generate_read_key,
)
from .const import (
    CLOUD_ENABLED,
    CONF_DEVICE_TYPE,
    CONF_READ_KEY,
    CONF_SERIAL,
    DEFAULT_PORT,
    DOMAIN,
    ISSUE_UNSUPPORTED_API,
    SUPPORTED_API,
    device_unique_id,
    issue_id,
)

_LOGGER = logging.getLogger(__name__)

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
        self._password: str | None = None
        self._token: str | None = None
        self._password_step = "credentials"

    def _client(self, read_key: str | None = None) -> HausMeterClient:
        assert self._host is not None
        return HausMeterClient(
            async_get_clientsession(self.hass), self._host, self._port, read_key
        )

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
        """Lokaler Weg: Adresse des Geräts eingeben."""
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
                await self.async_set_unique_id(
                    device_unique_id(identity.device_type, identity.serial)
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
            step_id="local",
            data_schema=self.add_suggested_values_to_schema(
                _host_schema(), user_input or {}
            ),
            errors=errors,
        )

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Gerät im Netz entdeckt."""
        props = discovery_info.properties
        device_type = props.get("type")
        serial = props.get("serial")
        if not device_type or not serial:
            return self.async_abort(reason="invalid_discovery_info")

        self._host = discovery_info.host
        self._port = discovery_info.port or DEFAULT_PORT
        await self.async_set_unique_id(device_unique_id(device_type, serial))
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
        instance = discovery_info.name.removesuffix(f".{discovery_info.type}")
        self._name = instance or props.get("product") or "HausMeter"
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
            password = user_input[CONF_PASSWORD]
            client = self._client()
            try:
                token = await client.async_login(password)
                try:
                    key_set = await client.async_read_key_set(token)
                except HausMeterError:
                    await client.async_logout(token)
                    raise
            except InvalidPassword:
                errors["base"] = "invalid_password"
            except TooManyAttempts:
                errors["base"] = "too_many_attempts"
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unerwarteter Fehler bei der Anmeldung")
                errors["base"] = "unknown"
            else:
                self._password = password
                self._token = token
                if key_set:
                    return await self.async_step_replace_key()
                return await self._async_create_read_key()

        return self.async_show_form(
            step_id=self._password_step,
            data_schema=PASSWORD_SCHEMA,
            errors=errors,
            description_placeholders=self._placeholders,
        )

    async def async_step_replace_key(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Es gibt schon einen Lese-Schlüssel: vor dem Ersetzen fragen."""
        return self.async_show_menu(
            step_id="replace_key",
            menu_options=["replace_key_confirm", "replace_key_cancel"],
            description_placeholders=self._placeholders,
        )

    async def async_step_replace_key_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Vorhandenen Schlüssel ersetzen."""
        return await self._async_create_read_key()

    async def async_step_replace_key_cancel(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Vorhandenen Schlüssel behalten und abbrechen."""
        await self._async_end_session()
        return self.async_abort(reason="read_key_kept")

    async def _async_end_session(self) -> None:
        if self._token is not None and self._host is not None:
            await self._client().async_logout(self._token)
        self._token = None
        self._password = None

    async def _async_create_read_key(self) -> ConfigFlowResult:
        assert self._token is not None and self._password is not None
        client = self._client()
        key = generate_read_key()
        error: str | None = None
        try:
            await client.async_set_read_key(self._token, self._password, key)
        except InvalidPassword:
            error = "invalid_password"
        except TooManyAttempts:
            error = "too_many_attempts"
        except DeviceNotSetUp:
            error = "device_not_set_up"
        except CannotConnect:
            error = "cannot_connect"
        finally:
            await self._async_end_session()

        if error == "device_not_set_up":
            return self.async_abort(reason=error)
        if error:
            return self.async_show_form(
                step_id=self._password_step,
                data_schema=PASSWORD_SCHEMA,
                errors={"base": error},
                description_placeholders=self._placeholders,
            )

        # Gegenprobe: liest das Gerät mit dem neuen Schlüssel?
        try:
            await self._client(key).async_get_catalog()
        except HausMeterError:
            return self.async_abort(reason="read_key_failed")
        return self._async_finish(key)

    def _async_finish(self, read_key: str) -> ConfigFlowResult:
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data_updates={CONF_READ_KEY: read_key}
            )
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_reload_and_abort(
                self._get_reconfigure_entry(),
                data_updates={
                    CONF_HOST: self._host,
                    CONF_PORT: self._port,
                    CONF_READ_KEY: read_key,
                },
            )
        return self.async_create_entry(
            title=self._name or "HausMeter",
            data={
                CONF_HOST: self._host,
                CONF_PORT: self._port,
                CONF_READ_KEY: read_key,
                CONF_DEVICE_TYPE: self._device_type,
                CONF_SERIAL: self._serial,
            },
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
                    return await self.async_step_credentials()
                except HausMeterError:
                    errors["base"] = "cannot_connect"
                else:
                    return self._async_finish(read_key)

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
