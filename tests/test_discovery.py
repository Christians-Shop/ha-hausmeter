"""Tests der Gerätesuche mit nachgebildetem mDNS."""

from __future__ import annotations

from ipaddress import ip_address
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import HomeAssistant
import pytest
from zeroconf import ServiceStateChange
from zeroconf.asyncio import AsyncServiceInfo

from custom_components.hausmeter.const import ZEROCONF_TYPE
from custom_components.hausmeter.discovery import async_search_devices

MODULE = "custom_components.hausmeter.discovery"


@pytest.fixture(autouse=True)
def fast_search():
    """Suche ohne Wartezeit und ohne Netz."""
    with (
        patch(f"{MODULE}.SEARCH_SECONDS", 0),
        patch(
            f"{MODULE}.zeroconf.async_get_async_instance",
            return_value=MagicMock(),
        ) as mock,
    ):
        yield mock


async def test_search_returns_present_devices(hass: HomeAssistant) -> None:
    """Gemeldete Geräte kommen zurück; abgemeldete und solche ohne Adresse nicht."""
    cancel = AsyncMock()

    def browser(instance, service_type, handlers):
        assert service_type == ZEROCONF_TYPE
        for name, change in (
            ("Keller", ServiceStateChange.Added),
            ("Weg", ServiceStateChange.Added),
            ("Weg", ServiceStateChange.Removed),
            ("Stumm", ServiceStateChange.Added),
            ("Anbau", ServiceStateChange.Added),
        ):
            handlers[0](
                zeroconf=instance,
                service_type=service_type,
                name=f"{name}.{service_type}",
                state_change=change,
            )
        return MagicMock(async_cancel=cancel)

    def service(service_type, name):
        info = AsyncServiceInfo(
            service_type,
            name,
            port=80,
            properties={"type": "t", "serial": "s"},
            server="geraet.local.",
            addresses=[]
            if name.startswith("Stumm")
            else [ip_address("192.0.2.5").packed],
        )
        info.async_request = AsyncMock(return_value=True)
        return info

    with (
        patch(f"{MODULE}.AsyncServiceBrowser", side_effect=browser),
        patch(f"{MODULE}.AsyncServiceInfo", side_effect=service),
    ):
        found = await async_search_devices(hass)

    assert [info.name for info in found] == [
        f"Anbau.{ZEROCONF_TYPE}",
        f"Keller.{ZEROCONF_TYPE}",
    ]
    assert found[0].host == "192.0.2.5"
    assert found[0].properties == {"type": "t", "serial": "s"}
    cancel.assert_awaited_once()


async def test_search_without_network(
    hass: HomeAssistant, fast_search, caplog: pytest.LogCaptureFixture
) -> None:
    """Geht die Suche nicht, bleibt der Weg über die Adresse."""
    fast_search.side_effect = OSError("kein Netz")
    assert await async_search_devices(hass) == []
    assert "Suche nach HausMeter-Geräten nicht möglich" in caplog.text
