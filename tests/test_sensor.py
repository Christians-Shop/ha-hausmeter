"""Tests von Einrichtung, Coordinator und Sensoren gegen die Gerätesimulation."""

from __future__ import annotations

from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.sensor import ATTR_STATE_CLASS, SensorStateClass
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.hausmeter import async_remove_config_entry_device
from custom_components.hausmeter.api import NotAHausMeter
from custom_components.hausmeter.const import (
    CATALOG_REFRESH,
    DOMAIN,
    SCAN_INTERVAL_ELECTRICITY,
    SCAN_INTERVAL_HEAT,
)

from .conftest import RunningDevice
from .simulator import load_fixture


async def _setup(hass: HomeAssistant, device: RunningDevice):
    entry = device.config_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _entity_id(hass: HomeAssistant, device: RunningDevice, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{device.unique_id}_{key}"
    )
    assert entity_id is not None, key
    return entity_id


async def _poll(hass: HomeAssistant, entry) -> None:
    """Eine Abfrage auslösen (statt Zeitreise: echte Sockets, echte Uhr)."""
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_electricity_sensors(hass: HomeAssistant, device: RunningDevice) -> None:
    """Stromzähler: Werte, Einheiten, Gerätetypen aus Rolle und `u`."""
    entry = await _setup(hass, device)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.update_interval == SCAN_INTERVAL_ELECTRICITY
    # Laufender Betrieb nur mit Lese-Schlüssel: keine Anmeldung, keine Sitzung.
    assert "POST /api/v1/login" not in device.sim.requests

    energy = hass.states.get(_entity_id(hass, device, "ch0.1-0:1.8.0"))
    assert energy.attributes[ATTR_UNIT_OF_MEASUREMENT] == "kWh"
    assert energy.attributes[ATTR_DEVICE_CLASS] == "energy"
    assert energy.attributes[ATTR_STATE_CLASS] == SensorStateClass.TOTAL_INCREASING
    assert float(energy.state) == pytest.approx(123.4567)
    assert energy.name == "HausMeter Strom 1A2B Energy import"

    power = hass.states.get(_entity_id(hass, device, "ch0.1-0:16.7.0"))
    assert power.state == "-2450"
    assert power.attributes[ATTR_UNIT_OF_MEASUREMENT] == "W"
    assert power.attributes[ATTR_DEVICE_CLASS] == "power"

    voltage = hass.states.get(_entity_id(hass, device, "ch0.1-0:32.7.0"))
    assert voltage.attributes[ATTR_DEVICE_CLASS] == "voltage"
    current = hass.states.get(_entity_id(hass, device, "ch0.1-0:31.7.0"))
    assert current.attributes[ATTR_DEVICE_CLASS] == "current"
    freq = hass.states.get(_entity_id(hass, device, "ch0.1-0:14.7.0"))
    assert freq.attributes[ATTR_DEVICE_CLASS] == "frequency"

    # Textdatenpunkt als Diagnose-Sensor.
    meter_id = er.async_get(hass).async_get(_entity_id(hass, device, "ch0.1-0:0.0.9"))
    assert meter_id.entity_category == "diagnostic"
    assert hass.states.get(meter_id.entity_id).state == "1 HAG 10 00 06 43 f0"

    # Unbekannte Kennzahl: angelegt, aber standardmäßig aus.
    unknown = er.async_get(hass).async_get(_entity_id(hass, device, "ch0.1-0:96.90.2"))
    assert unknown.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_device_registry(hass: HomeAssistant, device: RunningDevice) -> None:
    """Geräteeintrag mit Kennung `<deviceType>_<serialNumber>`."""
    await _setup(hass, device)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    dev = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, device.unique_id), entry.entry_id
    )
    assert dev is not None
    assert device.unique_id == "cts_wifi_ir_smi_v32_A1B2C3D4E5F6"
    assert dev.manufacturer == "Christians Technikshop"
    assert dev.model == "CTS WiFi IR SMI V32"
    assert dev.model_id == "cts_wifi_ir_smi_v32"
    assert dev.serial_number == "A1B2C3D4E5F6"
    assert dev.sw_version == "0.8.0"


async def test_stale_value_unavailable(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Fehlt ein Wert in /readings, ist die Entität unavailable statt alt."""
    entry = await _setup(hass, device)
    entity_id = _entity_id(hass, device, "ch0.1-0:16.7.0")
    assert hass.states.get(entity_id).state == "-2450"

    device.sim.readings = []
    await _poll(hass, entry)
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE


async def test_device_offline(hass: HomeAssistant, device: RunningDevice) -> None:
    """Gerät weg → unavailable; Eintrag bleibt geladen."""
    entry = await _setup(hass, device)
    entity_id = _entity_id(hass, device, "ch0.1-0:16.7.0")
    await device.server.close()
    await _poll(hass, entry)
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE
    assert entry.state is ConfigEntryState.LOADED


async def test_invalid_key_starts_reauth(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """401 auf den Schlüssel → Reauth-Dialog."""
    entry = await _setup(hass, device)
    # Schlüssel von Home Assistant in der Web-Oberfläche widerrufen.
    device.sim.read_keys.clear()
    await _poll(hass, entry)

    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1
    assert flows[0]["context"]["source"] == SOURCE_REAUTH
    assert flows[0]["context"]["entry_id"] == entry.entry_id


async def test_invalid_key_at_startup(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Schlüssel schon beim Start abgelehnt → Einrichtung scheitert mit Reauth."""
    entry = device.config_entry(read_key="veralteter-schluessel")
    device.sim.add_read_key("Skript")
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert any(
        f["context"]["source"] == SOURCE_REAUTH
        for f in hass.config_entries.flow.async_progress()
    )


async def test_device_unreachable_at_startup(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Gerät beim Start nicht erreichbar → später erneut versuchen."""
    entry = device.config_entry()
    await device.server.close()
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_entities_added_when_catalog_fills(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Nach einem Geräteneustart ist der Katalog leer; Sensoren kommen nach."""
    full = device.sim.datapoints
    device.sim.datapoints = {"v": 2, "channels": [], "datapoints": []}
    device.sim.readings = []
    entry = await _setup(hass, device)
    assert hass.states.async_entity_ids("sensor") == []

    device.sim.datapoints = full
    await _poll(hass, entry)
    assert hass.states.async_entity_ids("sensor")


async def test_catalog_reloaded_on_unknown_key(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Ein neuer Schlüssel in /readings lädt den Katalog sofort neu."""
    entry = await _setup(hass, device)
    device.sim.datapoints["datapoints"].append(
        {
            "key": "ch0.1-0:52.7.0",
            "name": "Spannung L2",
            "channel": "ch0",
            "obis": "1-0:52.7.0",
            "role": "voltage_l2",
            "u": 35,
        }
    )
    device.sim.readings.append({"datapointKey": "ch0.1-0:52.7.0", "value": 229.9})
    await _poll(hass, entry)
    assert hass.states.get(_entity_id(hass, device, "ch0.1-0:52.7.0")).state == "229.9"


async def test_catalog_refreshed_periodically(
    hass: HomeAssistant, device: RunningDevice, freezer: FrozenDateTimeFactory
) -> None:
    """Der Katalog wird nicht bei jeder Abfrage geladen, aber regelmäßig."""
    entry = await _setup(hass, device)

    def count() -> int:
        return device.sim.requests.count("GET /api/v1/datapoints")

    first = count()
    await _poll(hass, entry)
    assert count() == first
    freezer.tick(CATALOG_REFRESH)
    await _poll(hass, entry)
    assert count() == first + 1


async def test_second_channel_is_sub_device(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Zweiter Zähler (Zusatzmodul) wird eigenes Gerät über dem Lesekopf."""
    device.sim.datapoints["channels"].append({"key": "ch1", "name": "Wärmepumpe"})
    device.sim.datapoints["datapoints"].append(
        {
            "key": "ch1.1-0:1.8.0",
            "name": "Bezug gesamt",
            "channel": "ch1",
            "obis": "1-0:1.8.0",
            "role": "energy_import_total",
            "u": 30,
        }
    )
    device.sim.readings.append({"datapointKey": "ch1.1-0:1.8.0", "value": 1000})
    entry = await _setup(hass, device)

    registry = dr.async_get(hass)
    main = registry.async_get_device_by_identifier(
        (DOMAIN, device.unique_id), entry.entry_id
    )
    sub = registry.async_get_child_device_by_identifier(
        (DOMAIN, f"{device.unique_id}_ch1"), entry.entry_id
    )
    assert sub is not None
    assert sub.name == "Wärmepumpe"
    assert sub.parent_device_id == main.id
    state = hass.states.get(_entity_id(hass, device, "ch1.1-0:1.8.0"))
    assert float(state.state) == pytest.approx(1.0)


async def test_heat_meter(hass: HomeAssistant, heat_device: RunningDevice) -> None:
    """Wärmezähler: kWh, W, m³, m³/h, °C, K; langsamer Takt."""
    entry = await _setup(hass, heat_device)
    assert entry.runtime_data.update_interval == SCAN_INTERVAL_HEAT

    def state(key: str):
        return hass.states.get(_entity_id(hass, heat_device, key))

    assert float(state("ch0.heat_energy").state) == pytest.approx(15234.0)
    assert state("ch0.heat_energy").attributes[ATTR_UNIT_OF_MEASUREMENT] == "kWh"
    assert state("ch0.heat_power").state == "4200"
    volume = state("ch0.volume")
    assert volume.attributes[ATTR_UNIT_OF_MEASUREMENT] == "m³"
    assert float(volume.state) == pytest.approx(812.345)
    flow = state("ch0.volume_flow")
    assert flow.attributes[ATTR_UNIT_OF_MEASUREMENT] == "m³/h"
    assert float(flow.state) == pytest.approx(0.31)
    assert state("ch0.temperature_flow").attributes[ATTR_UNIT_OF_MEASUREMENT] == "°C"
    diff = state("ch0.temperature_difference")
    assert diff.attributes[ATTR_UNIT_OF_MEASUREMENT] == "K"
    assert diff.attributes[ATTR_DEVICE_CLASS] == "temperature_delta"
    assert diff.state == "14.2"


async def test_heat_meter_overdue(
    hass: HomeAssistant, heat_device: RunningDevice
) -> None:
    """Überfällige Auslesung: Firmware lässt die Werte aus /readings weg."""
    entry = await _setup(hass, heat_device)
    heat_device.sim.readings = []
    await _poll(hass, entry)
    entity_id = _entity_id(hass, heat_device, "ch0.heat_energy")
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE


async def test_diagnostics_redacts_key(
    hass: HomeAssistant, device: RunningDevice, hass_client
) -> None:
    """Der Lese-Schlüssel erscheint nicht in der Diagnose."""
    entry = await _setup(hass, device)
    diag = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert entry.data["read_key"] not in str(diag)
    assert diag["entry"]["data"]["read_key"] == "**REDACTED**"
    assert diag["values"]["ch0.1-0:16.7.0"] == -2450


async def test_remove_entry_revokes_own_key(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Beim Entfernen widerruft die Integration nur ihren eigenen Schlüssel."""
    script_id, _ = device.sim.add_read_key("Skript")
    entry = await _setup(hass, device)
    own_id = entry.data["read_key_id"]
    assert own_id in device.sim.read_keys
    await hass.config_entries.async_remove(entry.entry_id)
    assert list(device.sim.read_keys) == [script_id]


async def test_remove_entry_device_unreachable(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Gerät nicht erreichbar: Entfernen klappt trotzdem, der Schlüssel bleibt."""
    entry = await _setup(hass, device)
    await device.server.close()
    result = await hass.config_entries.async_remove(entry.entry_id)
    assert result == {"require_restart": False}
    assert hass.config_entries.async_get_entry(entry.entry_id) is None


async def test_unload(hass: HomeAssistant, device: RunningDevice) -> None:
    """Eintrag lässt sich entladen."""
    entry = await _setup(hass, device)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_rate_limited_while_polling(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """429 (jemand anderes hat falsche Schlüssel probiert) → unavailable, kein Reauth."""
    entry = await _setup(hass, device)
    device.sim.locked = True
    await _poll(hass, entry)
    assert (
        hass.states.get(_entity_id(hass, device, "ch0.1-0:16.7.0")).state
        == STATE_UNAVAILABLE
    )
    assert hass.config_entries.flow.async_progress() == []
    device.sim.locked = False
    await _poll(hass, entry)
    assert hass.states.get(_entity_id(hass, device, "ch0.1-0:16.7.0")).state == "-2450"


async def test_identity_unreadable_at_setup(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Ohne lesbare Identität wird das Gerät trotzdem eingerichtet."""
    with patch(
        "custom_components.hausmeter.api.HausMeterClient.async_get_identity",
        side_effect=NotAHausMeter,
    ):
        entry = await _setup(hass, device)
    assert entry.state is ConfigEntryState.LOADED


# ----------------------------------------------------------------------
# Veraltete Kindgeräte und Reparaturhinweise
# ----------------------------------------------------------------------


def _add_second_channel(device: RunningDevice) -> None:
    device.sim.datapoints["channels"].append({"key": "ch1", "name": "Wärmepumpe"})
    device.sim.datapoints["datapoints"].append(
        {
            "key": "ch1.1-0:1.8.0",
            "name": "Bezug gesamt",
            "channel": "ch1",
            "obis": "1-0:1.8.0",
            "role": "energy_import_total",
            "u": 30,
        }
    )
    device.sim.readings.append({"datapointKey": "ch1.1-0:1.8.0", "value": 1000})


async def test_remove_stale_child_device(
    hass: HomeAssistant, device: RunningDevice, hass_ws_client: WebSocketGenerator
) -> None:
    """Ein Kindgerät lässt sich erst löschen, wenn sein Kanal verschwunden ist."""
    assert await async_setup_component(hass, "config", {})
    _add_second_channel(device)
    entry = await _setup(hass, device)
    registry = dr.async_get(hass)
    main = registry.async_get_device_by_identifier(
        (DOMAIN, device.unique_id), entry.entry_id
    )
    sub = registry.async_get_child_device_by_identifier(
        (DOMAIN, f"{device.unique_id}_ch1"), entry.entry_id
    )
    client = await hass_ws_client(hass)

    # Kanal noch im Katalog, Lesekopf selbst: abgelehnt.
    for dev in (sub, main):
        response = await client.remove_device(dev.id)
        assert not response["success"]

    # Zusatzmodul abgezogen, Katalog ohne ch1 → löschbar.
    device.sim.datapoints = load_fixture("strom_datapoints.json")
    device.sim.readings = load_fixture("strom_readings.json")
    entry.runtime_data._catalog_loaded_at -= CATALOG_REFRESH
    await _poll(hass, entry)
    response = await client.remove_device(sub.id)
    assert response["success"]
    await hass.async_block_till_done()
    assert registry.async_get(sub.id) is None
    assert (
        er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{device.unique_id}_ch1.1-0:1.8.0"
        )
        is None
    )

    # Kommt der Kanal zurück, entstehen Gerät und Entität neu.
    _add_second_channel(device)
    await _poll(hass, entry)
    state = hass.states.get(_entity_id(hass, device, "ch1.1-0:1.8.0"))
    assert float(state.state) == pytest.approx(1.0)


async def test_remove_device_without_channel_identifier(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Ein Gerät ohne Kanal-Kennung (fremder Identifier) wird nicht gelöscht."""
    entry = await _setup(hass, device)
    fake = dr.DeviceEntry(config_entry_id=entry.entry_id, identifiers={("other", "x")})
    assert not await async_remove_config_entry_device(hass, entry, fake)


async def test_repair_firmware_too_old(
    hass: HomeAssistant, device: RunningDevice
) -> None:
    """Meldet das Gerät keine Kennung mehr: Hinweis; mit Kennung: Hinweis weg."""
    device.sim.identity_ids = False
    entry = await _setup(hass, device)
    issues = ir.async_get(hass)
    issue = issues.async_get_issue(DOMAIN, f"firmware_too_old_{entry.entry_id}")
    assert issue is not None
    assert issue.translation_placeholders["url"] == "http://127.0.0.1"
    # Werte kommen trotzdem.
    assert hass.states.get(_entity_id(hass, device, "ch0.1-0:1.8.0")).state != (
        STATE_UNAVAILABLE
    )

    device.sim.identity_ids = True
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert issues.async_get_issue(DOMAIN, f"firmware_too_old_{entry.entry_id}") is None

    device.sim.identity_ids = False
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_remove(entry.entry_id)
    assert issues.async_get_issue(DOMAIN, f"firmware_too_old_{entry.entry_id}") is None
