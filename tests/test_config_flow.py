"""Tests des Einrichtungsdialogs gegen die Gerätesimulation."""

from __future__ import annotations

import socket
from unittest.mock import patch

from homeassistant.config_entries import SOURCE_IGNORE, SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import (
    async_create_clientsession,
    async_get_clientsession,
)
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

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
    CONF_READ_KEY_ID,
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


@pytest.fixture(autouse=True)
def mock_search():
    """Gerätesuche ohne echtes mDNS; findet ohne weitere Angabe nichts."""
    with patch(
        "custom_components.hausmeter.config_flow.async_search_devices",
        return_value=[],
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
    [(key_id, stored)] = device.sim.read_keys.items()
    assert stored["label"].startswith("Home Assistant")
    assert data == {
        CONF_HOST: HOST,
        CONF_PORT: device.port,
        CONF_READ_KEY: stored["key"],
        CONF_READ_KEY_ID: key_id,
        CONF_DEVICE_TYPE: "cts_wifi_ir_smi_v32",
        CONF_SERIAL: "A1B2C3D4E5F6",
    }
    assert "geheim123" not in str(data)
    # Sitzung wieder freigegeben (das Gerät erlaubt nur 4).
    assert device.sim.sessions == set()
    assert "POST /api/v1/logout" in device.sim.requests


async def test_zeroconf_no_entry_without_confirmation(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Eine Entdeckung legt nie von selbst einen Eintrag an."""
    await _zeroconf(hass, device)
    assert hass.config_entries.async_entries(DOMAIN) == []
    assert device.sim.read_keys == {}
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


async def test_zeroconf_other_keys_untouched(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Schlüssel anderer Nutzer bleiben unverändert; keine Rückfrage."""
    script_id, script_key = device.sim.add_read_key("Skript")
    result = await _zeroconf(hass, device)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert device.sim.read_keys[script_id]["key"] == script_key
    assert len(device.sim.read_keys) == 2
    assert result["data"][CONF_READ_KEY] != script_key


async def test_zeroconf_read_keys_full(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Alle Plätze belegt: verständlicher Fehler, nichts wird ersetzt."""
    for n in range(4):
        device.sim.add_read_key(f"Nutzer {n}")
    before = dict(device.sim.read_keys)
    result = await _zeroconf(hass, device)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "read_keys_full"}
    assert device.sim.read_keys == before
    assert device.sim.sessions == set()

    # Nach dem Widerrufen eines Schlüssels klappt es.
    device.sim.read_keys.pop(next(iter(device.sim.read_keys)))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_zeroconf_firmware_without_read_keys(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Firmware ohne eigene Schlüssel (404): Abbruch „Firmware zu alt“."""
    device.sim.read_keys_supported = False
    result = await _zeroconf(hass, device)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "firmware_too_old"
    assert device.sim.sessions == set()


async def test_label_default_location(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Mit dem Standardnamen „Home“ heißt der Schlüssel nur „Home Assistant“."""
    hass.config.location_name = "Home"
    result = await _zeroconf(hass, device)
    await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    [stored] = device.sim.read_keys.values()
    assert stored["label"] == "Home Assistant"


async def test_label_contains_location_name(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Mit eigenem Standortnamen trägt der Schlüssel ihn, gekürzt auf 32 Zeichen."""
    hass.config.location_name = "Ferienhaus an der Nordseeküste Süd"
    result = await _zeroconf(hass, device)
    await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    [stored] = device.sim.read_keys.values()
    assert stored["label"] == "Home Assistant Ferienhaus an der"
    assert len(stored["label"]) <= 32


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
    # Ohne Cloud führt der Einstieg direkt in die Suche; hier findet sie nichts.
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "not_found"
    assert result["menu_options"] == ["local", "address"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "address"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "address"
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
    assert result["data"][CONF_SERIAL] == "A1B2C3D4E5F6"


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


async def test_manual_device_also_discovered(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Ein schon entdecktes Gerät lässt sich trotzdem per Adresse einrichten."""
    await _zeroconf(hass, device)
    result = await _manual(hass, device)
    assert result["step_id"] == "credentials"


# ----------------------------------------------------------------------
# Suche im Dialog
# ----------------------------------------------------------------------


async def _user(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    return result


def _discovered(hass: HomeAssistant) -> list[str | None]:
    return [
        flow["context"].get("unique_id")
        for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
        if flow["context"]["source"] == SOURCE_ZEROCONF
    ]


async def test_search_pick_device(
    hass: HomeAssistant, device: RunningDevice, heat_device: RunningDevice, mock_search
) -> None:
    """Gefundenes Gerät wählen → Passwort → Eintrag; das andere bleibt entdeckt."""
    mock_search.return_value = [device.zeroconf_info(), heat_device.zeroconf_info()]
    result = await _user(hass)
    assert result["step_id"] == "pick_device"
    options = result["data_schema"].schema[CONF_DEVICE].config["options"]
    assert [o["value"] for o in options] == [
        device.unique_id,
        heat_device.unique_id,
        "manual",
    ]
    assert options[0]["label"] == f"{device.sim.name} ({HOST})"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE: device.unique_id}
    )
    assert result["step_id"] == "credentials"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == device.unique_id
    assert result["data"][CONF_PORT] == device.port
    assert _discovered(hass) == [heat_device.unique_id]


async def test_search_closed_dialog_keeps_discovery(
    hass: HomeAssistant, device: RunningDevice, mock_search
) -> None:
    """Dialog weggeklickt: Das Gerät steht unter „Entdeckt“, ohne Eintrag."""
    mock_search.return_value = [device.zeroconf_info()]
    result = await _user(hass)
    hass.config_entries.flow.async_abort(result["flow_id"])
    assert _discovered(hass) == [device.unique_id]
    assert hass.config_entries.async_entries(DOMAIN) == []
    # Erneutes Öffnen legt keine zweite Entdeckung an.
    await _user(hass)
    assert _discovered(hass) == [device.unique_id]


async def test_search_pick_manual(
    hass: HomeAssistant, device: RunningDevice, mock_search
) -> None:
    """Statt eines gefundenen Geräts die Adresse eingeben."""
    mock_search.return_value = [device.zeroconf_info()]
    result = await _user(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE: "manual"}
    )
    assert result["step_id"] == "address"


async def test_search_again(
    hass: HomeAssistant, device: RunningDevice, mock_search
) -> None:
    """Nichts gefunden, „Erneut suchen“ findet das Gerät."""
    result = await _user(hass)
    assert result["step_id"] == "not_found"
    mock_search.return_value = [device.zeroconf_info()]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "local"}
    )
    assert result["step_id"] == "pick_device"


async def test_search_skips_configured_and_invalid(
    hass: HomeAssistant,
    device: RunningDevice,
    heat_device: RunningDevice,
    mock_search,
) -> None:
    """Eingerichtete Geräte und solche ohne Kennung werden nicht angeboten."""
    device.config_entry().add_to_hass(hass)
    mock_search.return_value = [
        device.zeroconf_info(),
        heat_device.zeroconf_info(serial=None),
    ]
    result = await _user(hass)
    assert result["step_id"] == "not_found"
    assert _discovered(hass) == []


async def test_search_offers_ignored_device(
    hass: HomeAssistant, device: RunningDevice, mock_search
) -> None:
    """Ein ignoriertes Gerät lässt sich im Dialog bewusst einrichten."""
    MockConfigEntry(
        domain=DOMAIN, unique_id=device.unique_id, source=SOURCE_IGNORE
    ).add_to_hass(hass)
    mock_search.return_value = [device.zeroconf_info()]
    result = await _user(hass)
    assert _discovered(hass) == []
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE: device.unique_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


# ----------------------------------------------------------------------
# Reauth und Rekonfiguration
# ----------------------------------------------------------------------


async def test_reauth(hass: HomeAssistant, device: RunningDevice) -> None:
    """Schlüssel in der Web-UI geändert → Passwort → neuer Schlüssel."""
    entry = device.config_entry()
    entry.add_to_hass(hass)
    old_id = entry.data[CONF_READ_KEY_ID]
    script_id, _ = device.sim.add_read_key("Skript")
    # Der Schlüssel von Home Assistant wird in der Web-Oberfläche widerrufen.
    del device.sim.read_keys[old_id]

    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "falsch"}
    )
    assert result["errors"] == {"base": "invalid_password"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    new_id = entry.data[CONF_READ_KEY_ID]
    assert new_id != old_id
    assert device.sim.read_keys[new_id]["key"] == entry.data[CONF_READ_KEY]
    assert set(device.sim.read_keys) == {script_id, new_id}


async def test_reauth_removes_old_own_key(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Gibt es den alten eigenen Schlüssel noch, wird er beim Erneuern widerrufen."""
    entry = device.config_entry()
    entry.add_to_hass(hass)
    old_id = entry.data[CONF_READ_KEY_ID]
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "geheim123"}
    )
    assert result["reason"] == "reauth_successful"
    assert old_id not in device.sim.read_keys
    assert list(device.sim.read_keys) == [entry.data[CONF_READ_KEY_ID]]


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
    device.sim.serial = "A1B2C3D4E5F8"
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


async def test_create_key_unexpected_error_logs_out(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Unerwarteter Fehler beim Anlegen: Sitzung wird trotzdem beendet."""
    result = await _zeroconf(hass, device)
    with patch(f"{API}.async_create_read_key", side_effect=RuntimeError):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "geheim123"}
        )
    assert result["errors"] == {"base": "unknown"}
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
    """Fehler beim Anlegen des Schlüssels führen zurück zur Passworteingabe."""
    result = await _zeroconf(hass, device)
    with patch(f"{API}.async_create_read_key", side_effect=side_effect):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "geheim123"}
        )
    assert result["step_id"] == "credentials"
    assert result["errors"] == {"base": error}
    assert device.sim.sessions == set()


async def test_set_key_device_not_set_up(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """409 beim Anlegen → Abbruch mit Hinweis."""
    result = await _zeroconf(hass, device)
    with patch(f"{API}.async_create_read_key", side_effect=DeviceNotSetUp):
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
    old_id = entry.data[CONF_READ_KEY_ID]
    device.sim.read_keys.clear()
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
    assert entry.data[CONF_READ_KEY_ID] != old_id
    assert (
        device.sim.read_keys[entry.data[CONF_READ_KEY_ID]]["key"]
        == entry.data[CONF_READ_KEY]
    )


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


# ----------------------------------------------------------------------
# HTTP-Sitzung des Dialogs
# ----------------------------------------------------------------------


async def test_login_cookie_not_in_shared_session(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Das Sitzungs-Cookie des Geräts landet nicht in Home Assistants Sitzung.

    Über einen Hostnamen geprüft: Cookies von IP-Adressen verwirft aiohttp
    ohnehin.
    """
    address = {
        "hostname": "lesekopf.test",
        "host": HOST,
        "port": device.port,
        "family": socket.AF_INET,
        "proto": 0,
        "flags": 0,
    }
    with patch("aiohttp.TCPConnector._resolve_host", return_value=[address]):
        result = await _manual(hass, device, "lesekopf.test")
        assert result["step_id"] == "credentials"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "geheim123"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "POST /api/v1/login" in device.sim.requests
    assert list(async_get_clientsession(hass).cookie_jar) == []


async def test_own_session_released_after_flow(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Der Dialog nutzt eine Sitzung für alle Schritte und gibt sie frei."""
    sessions = []

    def create(*args, **kwargs):
        sessions.append(async_create_clientsession(*args, **kwargs))
        return sessions[-1]

    with patch(
        "custom_components.hausmeter.config_flow.async_create_clientsession", create
    ):
        result = await _zeroconf(hass, device)
        for password in ("falsch", "geheim123"):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {CONF_PASSWORD: password}
            )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    [session] = sessions
    assert session.closed
