"""Diagnosedaten (ohne Lese-Schlüssel)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_READ_KEY
from .coordinator import HausMeterConfigEntry

TO_REDACT = {CONF_READ_KEY}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: HausMeterConfigEntry
) -> dict[str, Any]:
    """Diagnose für einen Eintrag."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "heat_meter": coordinator.is_heat_meter,
        "update_interval_s": (
            coordinator.update_interval.total_seconds()
            if coordinator.update_interval
            else None
        ),
        "channels": data.catalog.channels if data else {},
        "datapoints": [asdict(dp) for dp in data.catalog.datapoints.values()]
        if data
        else [],
        "values": data.values if data else {},
    }
