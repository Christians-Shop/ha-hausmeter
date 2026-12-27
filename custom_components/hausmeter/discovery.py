"""Suche nach HausMeter-Geräten im Heimnetz.

Home Assistant liest die Zeroconf-Dienste der Integrationen nur beim Start ein.
Eine Integration, die im laufenden Betrieb installiert wurde, findet deshalb bis
zum nächsten Neustart keine Geräte. Der Einrichtungsdialog sucht darum selbst.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Final

from homeassistant.components import zeroconf
from homeassistant.config_entries import SOURCE_ZEROCONF
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import discovery_flow
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from zeroconf import Error as ZeroconfError, ServiceStateChange, Zeroconf
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo

from .const import DOMAIN, ZEROCONF_TYPE

_LOGGER = logging.getLogger(__name__)

SEARCH_SECONDS: Final = 4
REQUEST_TIMEOUT_MS: Final = 3000


async def async_search_devices(hass: HomeAssistant) -> list[ZeroconfServiceInfo]:
    """Suche einige Sekunden nach Geräten, sortiert nach Namen."""
    names: set[str] = set()

    @callback
    def _changed(
        zeroconf: Zeroconf,
        service_type: str,
        name: str,
        state_change: ServiceStateChange,
    ) -> None:
        if state_change is ServiceStateChange.Removed:
            names.discard(name)
        else:
            names.add(name)

    try:
        instance = (await zeroconf.async_get_async_instance(hass)).zeroconf
        browser = AsyncServiceBrowser(instance, ZEROCONF_TYPE, handlers=[_changed])
        try:
            await asyncio.sleep(SEARCH_SECONDS)
        finally:
            await browser.async_cancel()
        services = [AsyncServiceInfo(ZEROCONF_TYPE, name) for name in sorted(names)]
        await asyncio.gather(
            *(
                service.async_request(instance, REQUEST_TIMEOUT_MS)
                for service in services
            )
        )
    except (OSError, ZeroconfError) as err:
        # Ohne Suche bleibt der Weg über die Adresse.
        _LOGGER.warning("Suche nach HausMeter-Geräten nicht möglich: %s", err)
        return []
    found = (zeroconf.info_from_service(service) for service in services)
    return [info for info in found if info is not None]


@callback
def async_announce_devices(
    hass: HomeAssistant, devices: list[ZeroconfServiceInfo]
) -> None:
    """Melde gefundene Geräte so, wie es die Entdeckung von Home Assistant tut.

    Sie stehen dann unter „Entdeckt“, auch wenn der Dialog geschlossen wird.
    Eingerichtet wird dadurch nichts.
    """
    for info in devices:
        discovery_flow.async_create_flow(
            hass,
            DOMAIN,
            {"source": SOURCE_ZEROCONF},
            info,
            discovery_key=discovery_flow.DiscoveryKey(
                domain=zeroconf.DOMAIN, key=(info.type, info.name), version=1
            ),
        )
