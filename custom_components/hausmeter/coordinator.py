"""Abfrage von Katalog und aktuellen Werten (DataUpdateCoordinator)."""

from __future__ import annotations

from dataclasses import dataclass
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    CannotConnect,
    Catalog,
    HausMeterClient,
    InvalidReadKey,
    TooManyAttempts,
)
from .const import (
    CATALOG_REFRESH,
    DOMAIN,
    SCAN_INTERVAL_ELECTRICITY,
    SCAN_INTERVAL_HEAT,
)

_LOGGER = logging.getLogger(__name__)

HEAT_ROLES = frozenset({"heat_energy", "heat_power", "volume", "volume_flow"})

type HausMeterConfigEntry = ConfigEntry[HausMeterCoordinator]


@dataclass(slots=True)
class HausMeterData:
    """Stand nach einer Abfrage."""

    catalog: Catalog
    values: dict[str, float]


class HausMeterCoordinator(DataUpdateCoordinator[HausMeterData]):
    """Fragt `/datapoints` (selten) und `/readings` (im Takt) ab.

    Fehlt ein Wert in `/readings`, ist er nicht aktuell — beim Stromzähler
    seit 60 s kein Telegramm, beim Wärmezähler älter als das Anderthalbfache
    des Abfragetakts. Die Entität ist dann `unavailable`, statt alte Zahlen
    zu zeigen.
    """

    config_entry: HausMeterConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: HausMeterConfigEntry,
        client: HausMeterClient,
    ) -> None:
        """Lege den Coordinator an."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL_ELECTRICITY,
        )
        self.client = client
        # Geräteregister-ID des Lesekopfs; Eltern der Kindgeräte je Kanal.
        self.device_id: str | None = None
        # Datapoints, für die schon eine Entität angelegt ist: Schlüssel → Kanal.
        self.known_datapoints: dict[str, str | None] = {}
        self._catalog: Catalog | None = None
        self._catalog_loaded_at = dt_util.utcnow()

    def channel_in_catalog(self, channel: str) -> bool:
        """Steht der Kanal im zuletzt geladenen Katalog?"""
        if self._catalog is None:
            return False
        return channel in self._catalog.channels or any(
            dp.channel == channel for dp in self._catalog.datapoints.values()
        )

    def forget_channel(self, channel: str) -> None:
        """Entitäten eines entfernten Kanals vergessen.

        Taucht der Kanal später wieder auf, legt die Sensor-Plattform seine
        Entitäten neu an.
        """
        for key in [k for k, ch in self.known_datapoints.items() if ch == channel]:
            del self.known_datapoints[key]

    @property
    def is_heat_meter(self) -> bool:
        """Führt der Katalog Wärmegrößen?"""
        if self._catalog is None:
            return False
        return any(dp.role in HEAT_ROLES for dp in self._catalog.datapoints.values())

    async def _async_load_catalog(self) -> Catalog:
        catalog = await self.client.async_get_catalog()
        self._catalog = catalog
        self._catalog_loaded_at = dt_util.utcnow()
        self.update_interval = (
            SCAN_INTERVAL_HEAT if self.is_heat_meter else SCAN_INTERVAL_ELECTRICITY
        )
        return catalog

    async def _async_update_data(self) -> HausMeterData:
        try:
            catalog = self._catalog
            if (
                catalog is None
                or not catalog.datapoints
                or dt_util.utcnow() - self._catalog_loaded_at >= CATALOG_REFRESH
            ):
                catalog = await self._async_load_catalog()
            values = await self.client.async_get_readings()
            # Ein unbekannter Schlüssel heißt: Der Katalog hat sich geändert.
            if any(key not in catalog.datapoints for key in values):
                catalog = await self._async_load_catalog()
        except InvalidReadKey as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_read_key"
            ) from err
        except TooManyAttempts as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="too_many_attempts"
            ) from err
        except CannotConnect as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        return HausMeterData(catalog=catalog, values=values)
