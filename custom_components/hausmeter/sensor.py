"""Sensoren aus dem Datenpunkt-Katalog des Geräts.

Jeder Datenpunkt aus `/api/v1/datapoints` wird ein Sensor. Die Kennung der
Entität ist `<Geräte-Kennung>_<datapointKey>`; der Schlüssel ist laut
Firmware über die Lebenszeit des Geräts stabil und derselbe wie im
Cloud-Kanal. Gerätetyp und Einheit leiten sich aus `role` und `u` ab.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    DEGREE,
    EntityCategory,
    UnitOfApparentPower,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfReactiveEnergy,
    UnitOfReactivePower,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import ChildDeviceInfo, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Datapoint
from .const import DOMAIN, MAIN_CHANNEL
from .coordinator import HausMeterConfigEntry, HausMeterCoordinator

PARALLEL_UPDATES = 0

# Der öffentliche Schlüssel des Zählers ist keine sinnvolle Anzeige.
HIDDEN_OBIS = frozenset({"129-129:199.130.5"})

# DLMS-Einheitencodes (`u` im Katalog) → Einheit in Home Assistant.
DLMS_UNITS: dict[int, str | None] = {
    5: UnitOfTime.HOURS,
    6: UnitOfTime.MINUTES,
    7: UnitOfTime.SECONDS,
    8: DEGREE,
    9: UnitOfTemperature.CELSIUS,
    13: UnitOfVolume.CUBIC_METERS,
    15: UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
    27: UnitOfPower.WATT,
    28: UnitOfApparentPower.VOLT_AMPERE,
    29: UnitOfReactivePower.VOLT_AMPERE_REACTIVE,
    30: UnitOfEnergy.WATT_HOUR,
    32: UnitOfReactiveEnergy.VOLT_AMPERE_REACTIVE_HOUR,
    33: UnitOfElectricCurrent.AMPERE,
    35: UnitOfElectricPotential.VOLT,
    44: UnitOfFrequency.HERTZ,
    52: UnitOfTemperature.KELVIN,
    255: None,
}
# Einheit als Text (`unit` im Katalog, gewinnt vor `u`).
TEXT_UNITS: dict[str, str] = {
    "l": UnitOfVolume.LITERS,
    "l/h": UnitOfVolumeFlowRate.LITERS_PER_HOUR,
}


@dataclass(frozen=True, slots=True)
class RoleSpec:
    """Wie eine Rolle in Home Assistant erscheint."""

    unit: str | None
    device_class: SensorDeviceClass | None
    state_class: SensorStateClass
    suggested_unit: str | None = None
    precision: int | None = None
    enabled: bool = True


def _energy(unit: str = UnitOfEnergy.WATT_HOUR) -> RoleSpec:
    return RoleSpec(
        unit,
        SensorDeviceClass.ENERGY,
        SensorStateClass.TOTAL_INCREASING,
        UnitOfEnergy.KILO_WATT_HOUR,
        3,
    )


def _measure(
    unit: str, device_class: SensorDeviceClass | None, precision: int
) -> RoleSpec:
    return RoleSpec(unit, device_class, SensorStateClass.MEASUREMENT, None, precision)


ROLE_SPECS: dict[str, RoleSpec] = {
    "energy_import_total": _energy(),
    "energy_import_t1": _energy(),
    "energy_import_t2": _energy(),
    "energy_export_total": _energy(),
    "energy_export_t1": _energy(),
    "energy_export_t2": _energy(),
    "energy_reactive_import": RoleSpec(
        UnitOfReactiveEnergy.VOLT_AMPERE_REACTIVE_HOUR,
        SensorDeviceClass.REACTIVE_ENERGY,
        SensorStateClass.TOTAL_INCREASING,
        UnitOfReactiveEnergy.KILO_VOLT_AMPERE_REACTIVE_HOUR,
        3,
        enabled=False,
    ),
    "energy_reactive_export": RoleSpec(
        UnitOfReactiveEnergy.VOLT_AMPERE_REACTIVE_HOUR,
        SensorDeviceClass.REACTIVE_ENERGY,
        SensorStateClass.TOTAL_INCREASING,
        UnitOfReactiveEnergy.KILO_VOLT_AMPERE_REACTIVE_HOUR,
        3,
        enabled=False,
    ),
    "power_total": _measure(UnitOfPower.WATT, SensorDeviceClass.POWER, 0),
    "power_l1": _measure(UnitOfPower.WATT, SensorDeviceClass.POWER, 0),
    "power_l2": _measure(UnitOfPower.WATT, SensorDeviceClass.POWER, 0),
    "power_l3": _measure(UnitOfPower.WATT, SensorDeviceClass.POWER, 0),
    "reactive_power_l1": replace(
        _measure(
            UnitOfReactivePower.VOLT_AMPERE_REACTIVE,
            SensorDeviceClass.REACTIVE_POWER,
            0,
        ),
        enabled=False,
    ),
    "reactive_power_l2": replace(
        _measure(
            UnitOfReactivePower.VOLT_AMPERE_REACTIVE,
            SensorDeviceClass.REACTIVE_POWER,
            0,
        ),
        enabled=False,
    ),
    "reactive_power_l3": replace(
        _measure(
            UnitOfReactivePower.VOLT_AMPERE_REACTIVE,
            SensorDeviceClass.REACTIVE_POWER,
            0,
        ),
        enabled=False,
    ),
    "voltage_l1": _measure(UnitOfElectricPotential.VOLT, SensorDeviceClass.VOLTAGE, 1),
    "voltage_l2": _measure(UnitOfElectricPotential.VOLT, SensorDeviceClass.VOLTAGE, 1),
    "voltage_l3": _measure(UnitOfElectricPotential.VOLT, SensorDeviceClass.VOLTAGE, 1),
    "current_l1": _measure(UnitOfElectricCurrent.AMPERE, SensorDeviceClass.CURRENT, 2),
    "current_l2": _measure(UnitOfElectricCurrent.AMPERE, SensorDeviceClass.CURRENT, 2),
    "current_l3": _measure(UnitOfElectricCurrent.AMPERE, SensorDeviceClass.CURRENT, 2),
    "frequency": _measure(UnitOfFrequency.HERTZ, SensorDeviceClass.FREQUENCY, 2),
    "power_factor": RoleSpec(
        None, SensorDeviceClass.POWER_FACTOR, SensorStateClass.MEASUREMENT, None, 2
    ),
    "phase_angle": replace(_measure(DEGREE, None, 1), enabled=False),
    "heat_energy": _energy(),
    "heat_power": _measure(UnitOfPower.WATT, SensorDeviceClass.POWER, 0),
    "volume": RoleSpec(
        UnitOfVolume.LITERS,
        SensorDeviceClass.VOLUME,
        SensorStateClass.TOTAL_INCREASING,
        UnitOfVolume.CUBIC_METERS,
        3,
    ),
    "volume_flow": RoleSpec(
        UnitOfVolumeFlowRate.LITERS_PER_HOUR,
        SensorDeviceClass.VOLUME_FLOW_RATE,
        SensorStateClass.MEASUREMENT,
        UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
        3,
    ),
    "temperature_flow": _measure(
        UnitOfTemperature.CELSIUS, SensorDeviceClass.TEMPERATURE, 1
    ),
    "temperature_return": _measure(
        UnitOfTemperature.CELSIUS, SensorDeviceClass.TEMPERATURE, 1
    ),
    # Eine Differenz in K ist keine Temperatur: Die Geräteklasse
    # temperature_delta rechnet K ↔ °C ohne den Versatz von 273,15.
    "temperature_difference": _measure(
        UnitOfTemperature.KELVIN, SensorDeviceClass.TEMPERATURE_DELTA, 2
    ),
}


def datapoint_unit(dp: Datapoint) -> str | None:
    """Einheit eines Datenpunkts in Home Assistant."""
    if dp.unit_text is not None:
        return TEXT_UNITS.get(dp.unit_text, dp.unit_text)
    if dp.unit_code is not None:
        return DLMS_UNITS.get(dp.unit_code)
    return None


def build_description(dp: Datapoint) -> SensorEntityDescription:
    """Leite die Beschreibung eines Sensors aus dem Katalogeintrag ab."""
    if dp.is_text:
        return SensorEntityDescription(
            key=dp.key,
            name=dp.name,
            entity_category=EntityCategory.DIAGNOSTIC,
        )

    unit = datapoint_unit(dp)
    spec = ROLE_SPECS.get(dp.role or "")
    if spec is not None and spec.unit == unit:
        return SensorEntityDescription(
            key=dp.key,
            translation_key=dp.role,
            native_unit_of_measurement=unit,
            device_class=spec.device_class,
            state_class=spec.state_class,
            suggested_unit_of_measurement=spec.suggested_unit,
            suggested_display_precision=spec.precision,
            entity_registry_enabled_default=spec.enabled,
        )
    # Unbekannte Rolle oder unerwartete Einheit: Wert mit Einheit zeigen, aber
    # ohne Geräteklasse (keine falsche Umrechnung) und standardmäßig aus.
    return SensorEntityDescription(
        key=dp.key,
        name=dp.name,
        native_unit_of_measurement=unit,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
    )


def channel_device_info(
    coordinator: HausMeterCoordinator, channel: str | None
) -> DeviceInfo | ChildDeviceInfo:
    """Gerät, zu dem ein Datenpunkt gehört.

    Kanal 0 ist das Gerät selbst. Ein zweiter Zähler (Zusatzmodul) wird ein
    Kindgerät des Lesekopfs — seit HA 2026.10 der vorgesehene Weg für
    logische Teile eines Geräts (`via_device` ist veraltet).
    """
    entry = coordinator.config_entry
    assert entry.unique_id is not None
    if channel in (None, MAIN_CHANNEL) or coordinator.device_id is None:
        return DeviceInfo(identifiers={(DOMAIN, entry.unique_id)})
    names = coordinator.data.catalog.channels if coordinator.data else {}
    number = channel.removeprefix("ch")
    fallback = (
        f"{entry.title} {int(number) + 1}"
        if number.isdigit()
        else f"{entry.title} {channel}"
    )
    return ChildDeviceInfo(
        identifiers={(DOMAIN, f"{entry.unique_id}_{channel}")},
        name=names.get(channel) or fallback,
        parent_device_id=coordinator.device_id,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HausMeterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensoren anlegen und neue Datenpunkte nachreichen."""
    coordinator = entry.runtime_data
    known = coordinator.known_datapoints

    @callback
    def _add_new() -> None:
        if coordinator.data is None:
            return
        new = [
            HausMeterSensor(coordinator, dp)
            for key, dp in coordinator.data.catalog.datapoints.items()
            if key not in known and dp.obis not in HIDDEN_OBIS
        ]
        known.update((entity.datapoint.key, entity.datapoint.channel) for entity in new)
        if new:
            async_add_entities(new)

    # Kurz nach dem Start des Geräts ist der Katalog leer; die Datenpunkte
    # erscheinen mit dem ersten Telegramm.
    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class HausMeterSensor(CoordinatorEntity[HausMeterCoordinator], SensorEntity):
    """Ein Datenpunkt des Zählers: Zahl oder Textangabe."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: HausMeterCoordinator, dp: Datapoint) -> None:
        """Lege den Sensor an."""
        super().__init__(coordinator)
        self.datapoint = dp
        self.entity_description = build_description(dp)
        self._attr_unique_id = f"{coordinator.config_entry.unique_id}_{dp.key}"
        self._attr_device_info = channel_device_info(coordinator, dp.channel)

    @property
    def _current(self) -> Datapoint | None:
        return self.coordinator.data.catalog.datapoints.get(self.datapoint.key)

    @property
    def available(self) -> bool:
        """Nur aktuelle Werte: fehlt der Wert in /readings, ist er veraltet."""
        if not super().available or self._current is None:
            return False
        if self.datapoint.is_text:
            return True
        return self.datapoint.key in self.coordinator.data.values

    @property
    def native_value(self) -> float | str | None:
        """Aktueller Wert."""
        if self.datapoint.is_text:
            current = self._current
            return current.text_value if current else None
        return self.coordinator.data.values.get(self.datapoint.key)
