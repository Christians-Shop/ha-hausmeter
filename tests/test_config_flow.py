"""Tests des Einrichtungsdialogs gegen die Gerätesimulation."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.hausmeter.api import (
    CannotConnect,
    DeviceNotSetUp,
    InvalidPassword,
    InvalidReadKey,
    TooManyAttempts,
)
from custom_components.hausmeter.const import (
    CONF_DEVICE_TYPE,
    CONF_READ_KEY,
    CONF_SERIAL,
    DOMAIN,
)

from .conftest import HOST, RunningDevice

pytestmark = pytest.mark.usefixtures("mock_setup_entry")


@pytest.fixture
def mock_setup_entry():
    """Den Eintrag nach dem Dialog nicht wirklich einrichten."""
    with patch(
        "custom_components.hausmeter.async_setup_entry", return_value=True
    ) as mock:
        yield mock


async def _zeroconf(hass: HomeAssistant, device: RunningDevice, **txt: str):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=device.zeroconf_info(**txt)
    )


# ----------------------------------------------------------------------
# Entdeckung
# ----------------------------------------------------------------------


async def test_zeroconf_creates_entry_with_read_key(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Entdeckt → Passwort → Eintrag; gespeichert wird nur der Schlüssel."""
    result = await _zeroconf(hass, device)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "credentials"
    assert result["description_placeholders"]["name"] == device.sim.name

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == device.sim.name
    assert result["result"].unique_id == device.unique_id
    data = result["data"]
    assert data == {
        CONF_HOST: HOST,
        CONF_PORT: device.port,
        CONF_READ_KEY: device.sim.read_key,
        CONF_DEVICE_TYPE: "cts_wifi_ir_smi_v32",
        CONF_SERIAL: "CTS-V32-000123",
    }
    assert "geheim123" not in str(data)
    assert 8 <= len(data[CONF_READ_KEY]) <= 64
    # Sitzung wieder freigegeben (das Gerät erlaubt nur 4).
    assert device.sim.sessions == set()
    assert "POST /api/v1/logout" in device.sim.requests


async def test_zeroconf_no_entry_without_confirmation(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Eine Entdeckung legt nie von selbst einen Eintrag an."""
    await _zeroconf(hass, device)
    assert hass.config_entries.async_entries(DOMAIN) == []
    assert device.sim.read_key is None
    assert not any(r.startswith("POST") for r in device.sim.requests)


async def test_zeroconf_wrong_password_then_right(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Falsches Passwort zeigt einen Fehler, danach geht es weiter."""
    result = await _zeroconf(hass, device)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "falsch"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_password"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_zeroconf_rate_limited(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """429 nach Fehlversuchen wird verständlich gemeldet."""
    device.sim.locked = True
    result = await _zeroconf(hass, device)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["errors"] == {"base": "too_many_attempts"}


async def test_zeroconf_existing_key_replace(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Vorhandener Schlüssel: erst fragen, dann ersetzen."""
    device.sim.read_key = "skript-schluessel"
    result = await _zeroconf(hass, device)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "replace_key"
    assert device.sim.read_key == "skript-schluessel"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "replace_key_confirm"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert device.sim.read_key == result["data"][CONF_READ_KEY] != "skript-schluessel"


async def test_zeroconf_existing_key_keep(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Vorhandener Schlüssel: Abbrechen lässt ihn unverändert."""
    device.sim.read_key = "skript-schluessel"
    result = await _zeroconf(hass, device)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "replace_key_cancel"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "read_key_kept"
    assert device.sim.read_key == "skript-schluessel"
    assert device.sim.sessions == set()


async def test_zeroconf_device_not_set_up(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """`setup=1`: erst am Gerät einrichten, dann weiter."""
    device.sim.password = None
    result = await _zeroconf(hass, device)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "device_not_set_up"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": "device_not_set_up"}

    device.sim.password = "neuespasswort"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "credentials"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "neuespasswort"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_zeroconf_updates_host_of_known_device(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Bekanntes Gerät mit neuer IP: Adresse nachführen, kein neuer Eintrag."""
    entry = device.config_entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_HOST: "192.0.2.99"}
    )
    result = await _zeroconf(hass, device)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == HOST


@pytest.mark.parametrize(
    ("txt", "reason"),
    [
        ({"serial": None}, "invalid_discovery_info"),
        ({"type": None}, "invalid_discovery_info"),
        ({"api": "2"}, "unsupported_api"),
    ],
)
async def test_zeroconf_rejects_bad_txt(
    hass: HomeAssistant, device: RunningDevice, txt: dict, reason: str
) -> None:
    """Unvollständige oder fremde Ankündigungen werden verworfen."""
    result = await _zeroconf(hass, device, **txt)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason


# ----------------------------------------------------------------------
# Manueller Weg
# ----------------------------------------------------------------------


async def _manual(hass: HomeAssistant, device: RunningDevice, host: str = HOST):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    # Ohne Cloud führt der Einstieg direkt in den lokalen Weg.
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "local"
    with patch("custom_components.hausmeter.config_flow.DEFAULT_PORT", device.port):
        return await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: host}
        )


async def test_manual_happy_path(hass: HomeAssistant, device: RunningDevice) -> None:
    """IP-Adresse → Passwort → Eintrag mit derselben Kennung wie per Zeroconf."""
    result = await _manual(hass, device)
    assert result["step_id"] == "credentials"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == device.unique_id
    assert result["data"][CONF_SERIAL] == "CTS-V32-000123"


async def test_manual_cannot_connect(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Nicht erreichbar → Fehler im Formular."""
    await device.server.close()
    result = await _manual(hass, device)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_manual_not_a_hausmeter(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Ein anderer Webserver wird erkannt."""
    with patch(
        "custom_components.hausmeter.api.HausMeterClient._request",
        return_value=(404, None, None),
    ):
        result = await _manual(hass, device)
    assert result["errors"] == {"base": "not_hausmeter"}


async def test_manual_device_not_set_up(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Gerät ohne Passwort → Hinweis im Formular."""
    device.sim.password = None
    result = await _manual(hass, device)
    assert result["errors"] == {"base": "device_not_set_up"}


async def test_manual_firmware_without_ids(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Ohne deviceType/Seriennummer keine Einrichtung (keine Ersatzkennung)."""
    device.sim.identity_ids = False
    result = await _manual(hass, device)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "firmware_too_old"


async def test_manual_already_configured(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Dasselbe Gerät manuell noch einmal → abgebrochen."""
    device.config_entry().add_to_hass(hass)
    result = await _manual(hass, device)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


# ----------------------------------------------------------------------
# Reauth und Rekonfiguration
# ----------------------------------------------------------------------


async def test_reauth(hass: HomeAssistant, device: RunningDevice) -> None:
    """Schlüssel in der Web-UI geändert → Passwort → neuer Schlüssel."""
    entry = device.config_entry()
    entry.add_to_hass(hass)
    device.sim.read_key = "in-der-web-ui-geaendert"

    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "falsch"}
    )
    assert result["errors"] == {"base": "invalid_password"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    # Auch hier wird vor dem Ersetzen gefragt.
    assert result["step_id"] == "replace_key"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "replace_key_confirm"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_READ_KEY] == device.sim.read_key


async def test_reconfigure_new_address(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Neue Adresse, Schlüssel gilt weiter."""
    entry = device.config_entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_HOST: "192.0.2.99"}
    )
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    with patch("custom_components.hausmeter.config_flow.DEFAULT_PORT", device.port):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == HOST


async def test_reconfigure_wrong_device(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Unter der neuen Adresse steht ein anderes Gerät."""
    entry = device.config_entry()
    entry.add_to_hass(hass)
    device.sim.serial = "CTS-V32-999999"
    result = await entry.start_reconfigure_flow(hass)
    with patch("custom_components.hausmeter.config_flow.DEFAULT_PORT", device.port):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"


# ----------------------------------------------------------------------
# Fehlerpfade
# ----------------------------------------------------------------------

API = "custom_components.hausmeter.api.HausMeterClient"


async def test_cloud_menu_when_enabled(hass: HomeAssistant) -> None:
    """Mit freigeschaltetem Cloud-Weg erscheint das Menü Lokal/Cloud."""
    with patch("custom_components.hausmeter.config_flow.CLOUD_ENABLED", True):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["local", "cloud"]


@pytest.mark.parametrize(
    ("side_effect", "error"),
    [(CannotConnect, "cannot_connect"), (RuntimeError, "unknown")],
)
async def test_login_errors_in_form(
    hass: HomeAssistant, device: RunningDevice, side_effect, error: str
) -> None:
    """Verbindungs- und unerwartete Fehler bei der Anmeldung."""
    result = await _zeroconf(hass, device)
    with patch(f"{API}.async_login", side_effect=side_effect):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "geheim123"}
        )
    assert result["errors"] == {"base": error}


async def test_config_read_fails_logs_out(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Scheitert das Lesen von readKeySet, wird die Sitzung trotzdem beendet."""
    result = await _zeroconf(hass, device)
    with patch(f"{API}.async_read_key_set", side_effect=CannotConnect):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "geheim123"}
        )
    assert result["errors"] == {"base": "cannot_connect"}
    assert device.sim.sessions == set()


@pytest.mark.parametrize(
    ("side_effect", "error"),
    [
        (InvalidPassword, "invalid_password"),
        (TooManyAttempts, "too_many_attempts"),
        (CannotConnect, "cannot_connect"),
    ],
)
async def test_set_key_errors_back_to_password(
    hass: HomeAssistant, device: RunningDevice, side_effect, error: str
) -> None:
    """Fehler beim Setzen des Schlüssels führen zurück zur Passworteingabe."""
    result = await _zeroconf(hass, device)
    with patch(f"{API}.async_set_read_key", side_effect=side_effect):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "geheim123"}
        )
    assert result["step_id"] == "credentials"
    assert result["errors"] == {"base": error}
    assert device.sim.sessions == set()


async def test_set_key_device_not_set_up(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """409 beim Setzen → Abbruch mit Hinweis."""
    result = await _zeroconf(hass, device)
    with patch(f"{API}.async_set_read_key", side_effect=DeviceNotSetUp):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "geheim123"}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "device_not_set_up"


async def test_new_key_not_accepted(hass: HomeAssistant, device: RunningDevice) -> None:
    """Gegenprobe mit dem neuen Schlüssel scheitert → Abbruch."""
    result = await _zeroconf(hass, device)
    with patch(f"{API}.async_get_catalog", side_effect=InvalidReadKey):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "geheim123"}
        )
    assert result["reason"] == "read_key_failed"


async def test_device_not_set_up_step_unreachable(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Gerät verschwindet während der Einrichtung am Gerät."""
    device.sim.password = None
    result = await _zeroconf(hass, device)
    await device.server.close()
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": "cannot_connect"}


async def test_reconfigure_key_rejected_asks_password(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Neue Adresse, Schlüssel gilt dort nicht → Passwort → neuer Schlüssel."""
    entry = device.config_entry()
    entry.add_to_hass(hass)
    device.sim.read_key = None
    result = await entry.start_reconfigure_flow(hass)
    with patch("custom_components.hausmeter.config_flow.DEFAULT_PORT", device.port):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST}
        )
        assert result["step_id"] == "credentials"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "geheim123"}
        )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_READ_KEY] == device.sim.read_key


async def test_reconfigure_errors(hass: HomeAssistant, device: RunningDevice) -> None:
    """Rekonfiguration: nicht erreichbar bzw. Lesefehler."""
    entry = device.config_entry()
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    with patch("custom_components.hausmeter.config_flow.DEFAULT_PORT", device.port):
        with patch(f"{API}.async_get_catalog", side_effect=CannotConnect):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {CONF_HOST: HOST}
            )
        assert result["errors"] == {"base": "cannot_connect"}
        await device.server.close()
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST}
        )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_zeroconf_newer_api_on_known_device_raises_issue(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Eingerichtetes Gerät meldet neuere API: Reparaturhinweis, später wieder weg."""
    entry = device.config_entry()
    entry.add_to_hass(hass)
    issues = ir.async_get(hass)
    issue_key = f"unsupported_api_{entry.entry_id}"

    result = await _zeroconf(hass, device, api="2")
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unsupported_api"
    issue = issues.async_get_issue(DOMAIN, issue_key)
    assert issue is not None
    assert issue.translation_placeholders == {"name": entry.title, "api": "2"}

    result = await _zeroconf(hass, device)
    assert result["reason"] == "already_configured"
    assert issues.async_get_issue(DOMAIN, issue_key) is None
