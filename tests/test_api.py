"""Tests des API-Clients: Abbildung der HTTP-Antworten auf Fehler."""

from __future__ import annotations

from collections.abc import AsyncGenerator

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.hausmeter.api import (
    CannotConnect,
    DeviceNotSetUp,
    HausMeterClient,
    InvalidPassword,
    InvalidReadKey,
    NotAHausMeter,
    ReadKeysFull,
    ReadKeysUnsupported,
    TooManyAttempts,
)

from .simulator import load_fixture

BASE = "http://192.0.2.10:80/api/v1"


@pytest.fixture
async def client(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> AsyncGenerator[HausMeterClient]:
    """Client gegen den HTTP-Mock."""
    session = aioclient_mock.create_session(hass.loop)
    yield HausMeterClient(session, "192.0.2.10", read_key="k" * 20)
    await session.close()


def test_ipv6_base_url(hass: HomeAssistant) -> None:
    """IPv6-Adressen stehen in eckigen Klammern."""
    client = HausMeterClient(None, "fe80::1")  # type: ignore[arg-type]
    assert client._base == "http://[fe80::1]:80/api/v1"


async def test_identity_requires_hausmeter_401(
    client: HausMeterClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Ein 200 oder ein 401 ohne Identität ist kein HausMeter."""
    aioclient_mock.get(f"{BASE}/status", status=401, json={"error": "nope"})
    with pytest.raises(NotAHausMeter):
        await client.async_get_identity()


async def test_identity_without_ids(
    client: HausMeterClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Heutige Firmware: nur dev/product/setupRequired/mdns."""
    aioclient_mock.get(
        f"{BASE}/status",
        status=401,
        json={
            "error": "Anmeldung erforderlich",
            "dev": "Zähler Keller",
            "product": "CTS WiFi IR SMI V32",
            "setupRequired": False,
            "mdns": "hausmeter-1a2b.local",
        },
    )
    identity = await client.async_get_identity()
    assert identity.name == "Zähler Keller"
    assert identity.device_type is None
    assert identity.serial is None


@pytest.mark.parametrize(
    ("status", "error"),
    [(401, InvalidPassword), (429, TooManyAttempts), (500, CannotConnect)],
)
async def test_login_errors(
    client: HausMeterClient,
    aioclient_mock: AiohttpClientMocker,
    status: int,
    error: type[Exception],
) -> None:
    """Fehler der Anmeldung."""
    aioclient_mock.post(f"{BASE}/login", status=status, json={"error": "x"})
    with pytest.raises(error):
        await client.async_login("pw")


async def test_login_without_cookie(
    client: HausMeterClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """200 ohne Sitzungs-Cookie ist ein Fehler, kein Erfolg."""
    aioclient_mock.post(f"{BASE}/login", json={"ok": True})
    with pytest.raises(CannotConnect):
        await client.async_login("pw")


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (403, {"error": "x"}, InvalidPassword),
        (401, {"error": "x"}, InvalidPassword),
        (404, None, ReadKeysUnsupported),
        (409, {"error": "x"}, DeviceNotSetUp),
        (409, {"error": "x", "code": "read_keys_full"}, ReadKeysFull),
        (429, {"error": "x"}, TooManyAttempts),
        (400, {"error": "x"}, CannotConnect),
        (201, {"label": "Home Assistant"}, CannotConnect),
    ],
)
async def test_create_read_key_errors(
    client: HausMeterClient,
    aioclient_mock: AiohttpClientMocker,
    status: int,
    body: dict | None,
    error: type[Exception],
) -> None:
    """Fehler beim Anlegen eines Schlüssels; 201 ohne id/key ist kein Erfolg."""
    aioclient_mock.post(f"{BASE}/read-keys", status=status, json=body)
    with pytest.raises(error):
        await client.async_create_read_key("token", "pw", "Home Assistant")


async def test_create_read_key(
    client: HausMeterClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Das Gerät erzeugt den Schlüssel und gibt id, Name und Schlüssel zurück."""
    aioclient_mock.post(
        f"{BASE}/read-keys",
        status=201,
        json={"id": "a1b2c3d4", "label": "Home Assistant", "key": "s" * 43},
    )
    read_key = await client.async_create_read_key("token", "pw", "Home Assistant")
    assert (read_key.id, read_key.key, read_key.label) == (
        "a1b2c3d4",
        "s" * 43,
        "Home Assistant",
    )


@pytest.mark.parametrize(
    ("status", "error"), [(401, InvalidReadKey), (500, CannotConnect)]
)
async def test_revoke_own_read_key_errors(
    client: HausMeterClient,
    aioclient_mock: AiohttpClientMocker,
    status: int,
    error: type[Exception],
) -> None:
    """Widerrufen des eigenen Schlüssels: 401 = schon weg, sonst Verbindungsfehler."""
    aioclient_mock.delete(f"{BASE}/read-keys/self", status=status, json={"error": "x"})
    with pytest.raises(error):
        await client.async_revoke_own_read_key()


@pytest.mark.parametrize(
    ("status", "error"),
    [(401, InvalidReadKey), (429, TooManyAttempts), (500, CannotConnect)],
)
async def test_read_with_key_errors(
    client: HausMeterClient,
    aioclient_mock: AiohttpClientMocker,
    status: int,
    error: type[Exception],
) -> None:
    """Fehler beim Lesen mit Schlüssel."""
    aioclient_mock.get(f"{BASE}/readings", status=status, json={"error": "x"})
    with pytest.raises(error):
        await client.async_get_readings()


async def test_bearer_header(
    client: HausMeterClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Der Schlüssel geht als Header, nicht als `?key=` (landet sonst in Logs)."""
    aioclient_mock.get(f"{BASE}/readings", json=[])
    await client.async_get_readings()
    _, url, _, headers = aioclient_mock.mock_calls[0]
    assert "key=" not in str(url)
    assert headers["Authorization"] == "Bearer " + "k" * 20


async def test_tolerates_odd_bodies(
    client: HausMeterClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Unerwartete Formen führen zu leeren Ergebnissen, nicht zu Abstürzen."""
    aioclient_mock.get(f"{BASE}/datapoints", text="kein json")
    aioclient_mock.get(
        f"{BASE}/readings",
        json=[
            "x",
            {"datapointKey": "a", "value": True},
            {"datapointKey": "b", "value": "1"},
            {"datapointKey": "c", "value": 1.5},
        ],
    )
    assert (await client.async_get_catalog()).datapoints == {}
    assert await client.async_get_readings() == {"c": 1.5}


async def test_readings_204_and_non_list(
    client: HausMeterClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """204 und Nicht-Listen ergeben keine Werte."""
    aioclient_mock.get(f"{BASE}/readings", status=204)
    assert await client.async_get_readings() == {}
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/readings", json={"x": 1})
    assert await client.async_get_readings() == {}


async def test_catalog_skips_bad_entries(
    client: HausMeterClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Einträge ohne Schlüssel werden übersprungen."""
    aioclient_mock.get(
        f"{BASE}/datapoints",
        json={
            "channels": [{"key": "ch0", "name": "A"}, "x"],
            "datapoints": [{"name": "ohne Schlüssel"}, {"key": "ch0.x", "u": 27}],
        },
    )
    catalog = await client.async_get_catalog()
    assert list(catalog.datapoints) == ["ch0.x"]
    assert catalog.channels == {"ch0": "A"}


async def test_identity_from_real_device_response(
    client: HausMeterClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """401 von /status, wie ein echtes Gerät ihn sendet (Kennungen ersetzt)."""
    aioclient_mock.get(
        f"{BASE}/status", status=401, json=load_fixture("strom_status_401.json")
    )
    identity = await client.async_get_identity()
    assert identity.device_type == "cts_wifi_ir_smi_v32"
    assert identity.serial == "000000000001"
    assert identity.firmware == "0.8.0-dev.g0000000"
    assert identity.product == "CTS WiFi IR SMI V32"
    assert identity.name == "HausMeter Test"
    assert not identity.setup_required
