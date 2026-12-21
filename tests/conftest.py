"""Gemeinsame Test-Fixtures."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from ipaddress import ip_address

from aiohttp.test_utils import TestServer
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hausmeter.const import (
    CONF_DEVICE_TYPE,
    CONF_READ_KEY,
    CONF_READ_KEY_ID,
    CONF_SERIAL,
    DOMAIN,
    device_unique_id,
)

from .simulator import DeviceSimulator

HOST = "127.0.0.1"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Eigene Integrationen in jedem Test laden."""


@dataclass
class RunningDevice:
    """Ein laufendes simuliertes Gerät."""

    sim: DeviceSimulator
    server: TestServer
    port: int

    @property
    def unique_id(self) -> str:
        """Erwartete Geräte-Kennung."""
        return device_unique_id(self.sim.device_type, self.sim.serial)

    def zeroconf_info(self, **txt: str) -> ZeroconfServiceInfo:
        """Zeroconf-Eintrag, wie ihn die Firmware ankündigen soll."""
        properties = {
            "type": self.sim.device_type,
            "serial": self.sim.serial,
            "fw": "0.8.0",
            "setup": "1" if self.sim.setup_required else "0",
            "api": "1",
            "product": "CTS WiFi IR SMI V32",
        } | txt
        return ZeroconfServiceInfo(
            ip_address=ip_address(HOST),
            ip_addresses=[ip_address(HOST)],
            hostname="hausmeter-1a2b.local.",
            name=f"{self.sim.name}._hausmeter._tcp.local.",
            port=self.port,
            type="_hausmeter._tcp.local.",
            properties={k: v for k, v in properties.items() if v is not None},
        )

    def config_entry(self, read_key: str | None = None) -> MockConfigEntry:
        """Eingerichteter Eintrag für dieses Gerät.

        Ohne `read_key` legt der Simulator einen Schlüssel „Home Assistant“ an;
        mit `read_key` steht genau dieser im Eintrag (das Gerät kennt ihn nicht).
        """
        key_id: str | None = None
        if read_key is None:
            key_id, read_key = self.sim.add_read_key("Home Assistant")
        return MockConfigEntry(
            domain=DOMAIN,
            title=self.sim.name,
            unique_id=self.unique_id,
            data={
                CONF_HOST: HOST,
                CONF_PORT: self.port,
                CONF_READ_KEY: read_key,
                CONF_READ_KEY_ID: key_id,
                CONF_DEVICE_TYPE: self.sim.device_type,
                CONF_SERIAL: self.sim.serial,
            },
        )


async def _start(sim: DeviceSimulator) -> TestServer:
    server = TestServer(sim.app(), host=HOST)
    await server.start_server()
    return server


@pytest.fixture
async def device(
    hass: HomeAssistant, socket_enabled: None
) -> AsyncGenerator[RunningDevice]:
    """Simulierter Stromzähler-Lesekopf (echter HTTP-Server auf 127.0.0.1)."""
    server = await _start(sim := DeviceSimulator("strom"))
    yield RunningDevice(sim, server, server.port)
    await server.close()


@pytest.fixture
async def heat_device(
    hass: HomeAssistant, socket_enabled: None
) -> AsyncGenerator[RunningDevice]:
    """Simulierter Wärmezähler-Lesekopf."""
    server = await _start(sim := DeviceSimulator("waerme", serial="A1B2C3D4E5F7"))
    yield RunningDevice(sim, server, server.port)
    await server.close()
