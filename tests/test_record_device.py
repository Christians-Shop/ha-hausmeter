"""Mitschnitt-Skript (scripts/record_device.py) gegen die Simulation."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from .conftest import HOST, RunningDevice

_SPEC = importlib.util.spec_from_file_location(
    "record_device",
    Path(__file__).parent.parent / "scripts" / "record_device.py",
)
assert _SPEC is not None and _SPEC.loader is not None
record_device = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(record_device)


async def test_record_and_anonymize(device: RunningDevice, tmp_path: Path) -> None:
    """Ganzer Ablauf: eigener Schlüssel angelegt und widerrufen, Kennungen entfernt."""
    device.sim.firmware = "0.8.0-dev.gabc1234"
    ha_id, ha_key = device.sim.add_read_key("Home Assistant")
    created: list[str] = []
    original = device.sim.add_read_key

    def spy(label: str, key: str | None = None) -> tuple[str, str]:
        result = original(label, key)
        created.append(result[1])
        return result

    device.sim.add_read_key = spy  # type: ignore[method-assign]
    rec = record_device.Recorder(tmp_path)
    await record_device.run(HOST, device.port, "geheim123", rec)
    rec.write(record_device.anonymize(rec.raw))

    assert rec.failures == 0
    # Der Schlüssel von Home Assistant bleibt, der eigene ist wieder weg.
    assert device.sim.read_keys == {ha_id: {"key": ha_key, "label": "Home Assistant"}}
    assert device.sim.sessions == set()

    everything = "".join(p.read_text("utf-8") for p in tmp_path.rglob("*.json"))
    assert "geheim123" not in everything
    assert created and created[0] not in everything
    assert ha_key not in everything

    anon = tmp_path / "anonymized"
    identity = json.loads((anon / "status_401.json").read_text("utf-8"))
    assert identity["serialNumber"] == record_device.FAKE_SERIAL
    assert identity["dev"] == record_device.FAKE_NAME
    assert identity["fwVersion"] == "0.8.0-dev.g0000000"
    anon_text = "".join(p.read_text("utf-8") for p in anon.glob("*.json"))
    assert device.sim.serial not in anon_text
    assert "1 HAG 10 00 06 43 f0" not in anon_text
    readings = json.loads((anon / "readings.json").read_text("utf-8"))
    assert readings == device.sim.readings


async def test_old_firmware_and_wrong_password(
    device: RunningDevice, tmp_path: Path
) -> None:
    """Fehlende Kennung wird gemeldet; falsches Passwort bricht vor dem Schlüssel ab."""
    device.sim.identity_ids = False
    rec = record_device.Recorder(tmp_path)
    await record_device.run(HOST, device.port, "falsch", rec)

    assert rec.failures == 4  # deviceType, serialNumber, fwVersion, Anmeldung
    assert device.sim.read_keys == {}
    assert "datapoints" not in rec.raw
