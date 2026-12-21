"""Client für die lokale REST-API der HausMeter-Geräte.

Schnittstelle: `http://<gerät>/api/v1/…`, Port 80. Die Integration nutzt
die Sitzung (Cookie `cts_session`) nur im Einrichtungsdialog, um einen eigenen,
benannten Lese-Schlüssel anzulegen; danach liest sie ausschließlich mit diesem
Schlüssel. Schlüssel anderer Nutzer des Geräts fasst sie nie an.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from typing import Any

import aiohttp

from .const import DEFAULT_PORT

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=10)
SESSION_COOKIE = "cts_session"


class HausMeterError(Exception):
    """Basis aller Fehler des Clients."""


class CannotConnect(HausMeterError):
    """Gerät nicht erreichbar oder Antwort nicht lesbar."""


class InvalidReadKey(HausMeterError):
    """Der Lese-Schlüssel wurde abgelehnt (401)."""


class InvalidPassword(HausMeterError):
    """Das Geräte-Passwort ist falsch (Anmeldung 401, Schlüssel setzen 403)."""


class TooManyAttempts(HausMeterError):
    """Das Gerät sperrt nach 5 Fehlversuchen 60 s lang (429)."""


class ReadKeysFull(HausMeterError):
    """Alle Plätze für Lese-Schlüssel am Gerät sind belegt (409)."""


class ReadKeysUnsupported(HausMeterError):
    """Die Firmware kennt keine eigenen Lese-Schlüssel (404)."""


class DeviceNotSetUp(HausMeterError):
    """Am Gerät ist noch kein Passwort gesetzt (Einrichtungszustand, 409)."""


class NotAHausMeter(HausMeterError):
    """Unter der Adresse antwortet kein HausMeter-Gerät."""


@dataclass(frozen=True, slots=True)
class DeviceIdentity:
    """Was das Gerät ohne Anmeldung über sich verrät (401 von /status)."""

    name: str | None
    product: str | None
    setup_required: bool
    device_type: str | None = None
    serial: str | None = None
    firmware: str | None = None


@dataclass(frozen=True, slots=True)
class Datapoint:
    """Ein Eintrag aus dem Katalog `/api/v1/datapoints`."""

    key: str
    name: str
    channel: str | None
    obis: str | None
    role: str | None
    unit_code: int | None
    unit_text: str | None
    is_text: bool
    text_value: str | None


@dataclass(slots=True)
class Catalog:
    """Katalog der Datenpunkte und Kanäle."""

    channels: dict[str, str] = field(default_factory=dict)
    datapoints: dict[str, Datapoint] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ReadKey:
    """Ein am Gerät angelegter Lese-Schlüssel; `key` gibt es nur beim Anlegen."""

    id: str
    key: str
    label: str


def _parse_datapoint(raw: dict[str, Any]) -> Datapoint | None:
    key = raw.get("key")
    if not isinstance(key, str) or not key:
        return None
    unit_code = raw.get("u")
    unit_text = raw.get("unit")
    is_text = raw.get("type") == "string"
    value = raw.get("value")
    return Datapoint(
        key=key,
        name=str(raw.get("name") or key),
        channel=raw.get("channel") if isinstance(raw.get("channel"), str) else None,
        obis=raw.get("obis") if isinstance(raw.get("obis"), str) else None,
        role=raw.get("role") if isinstance(raw.get("role"), str) else None,
        unit_code=unit_code if isinstance(unit_code, int) else None,
        unit_text=unit_text if isinstance(unit_text, str) else None,
        is_text=is_text,
        text_value=str(value) if is_text and value is not None else None,
    )


class HausMeterClient:
    """Zugriff auf ein Gerät."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int = DEFAULT_PORT,
        read_key: str | None = None,
    ) -> None:
        """Lege den Client an."""
        self._session = session
        self.host = host
        self.port = port
        self.read_key = read_key
        bracketed = f"[{host}]" if ":" in host and not host.startswith("[") else host
        self._base = f"http://{bracketed}:{port}/api/v1"

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        token: str | None = None,
        use_key: bool = False,
    ) -> tuple[int, Any, aiohttp.ClientResponse]:
        headers: dict[str, str] = {}
        if token is not None:
            headers["Cookie"] = f"{SESSION_COOKIE}={token}"
        if use_key and self.read_key:
            headers["Authorization"] = f"Bearer {self.read_key}"
        try:
            async with self._session.request(
                method,
                f"{self._base}{path}",
                json=json,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
                allow_redirects=False,
            ) as resp:
                body: Any = None
                if resp.status != 204:
                    text = await resp.text()
                    if text:
                        try:
                            body = await resp.json(content_type=None)
                        except ValueError:
                            body = None
                return resp.status, body, resp
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CannotConnect(str(err) or type(err).__name__) from err

    # ------------------------------------------------------------------
    # Ohne Anmeldung
    # ------------------------------------------------------------------

    async def async_get_identity(self) -> DeviceIdentity:
        """Lies die Identität aus dem offenen 401 von `GET /status`."""
        status, body, _ = await self._request("GET", "/status")
        if status != 401 or not isinstance(body, dict) or "setupRequired" not in body:
            raise NotAHausMeter(f"unerwartete Antwort {status}")
        serial = body.get("serialNumber")
        return DeviceIdentity(
            name=body.get("dev") or None,
            product=body.get("product") or None,
            setup_required=bool(body.get("setupRequired")),
            device_type=body.get("deviceType") or None,
            serial=str(serial) if serial else None,
            firmware=body.get("fwVersion") or None,
        )

    # ------------------------------------------------------------------
    # Mit Sitzung (nur im Einrichtungsdialog)
    # ------------------------------------------------------------------

    async def async_login(self, password: str) -> str:
        """Melde dich an und gib den Sitzungs-Token zurück."""
        status, _, resp = await self._request(
            "POST", "/login", json={"password": password}
        )
        if status == 401:
            raise InvalidPassword
        if status == 429:
            raise TooManyAttempts
        if status != 200:
            raise CannotConnect(f"Anmeldung: HTTP {status}")
        morsel = resp.cookies.get(SESSION_COOKIE)
        if morsel is None or not morsel.value:
            raise CannotConnect("Anmeldung ohne Sitzungs-Cookie")
        return morsel.value

    async def async_create_read_key(
        self, token: str, password: str, label: str
    ) -> ReadKey:
        """Lege einen eigenen, benannten Lese-Schlüssel an (`POST /read-keys`).

        Das Gerät erzeugt den Schlüssel und gibt ihn nur in dieser Antwort
        heraus. Vorhandene Schlüssel bleiben unberührt.
        """
        status, body, _ = await self._request(
            "POST",
            "/read-keys",
            json={"current": password, "label": label},
            token=token,
        )
        if status in (401, 403):
            raise InvalidPassword
        if status == 404:
            raise ReadKeysUnsupported
        if status == 409:
            if isinstance(body, dict) and body.get("code") == "read_keys_full":
                raise ReadKeysFull
            raise DeviceNotSetUp
        if status == 429:
            raise TooManyAttempts
        if status not in (200, 201) or not isinstance(body, dict):
            raise CannotConnect(f"Schlüssel anlegen: HTTP {status}")
        key_id, key = body.get("id"), body.get("key")
        if (
            not isinstance(key_id, str)
            or not key_id
            or not isinstance(key, str)
            or not key
        ):
            raise CannotConnect("Schlüssel anlegen: Antwort ohne id oder key")
        return ReadKey(id=key_id, key=key, label=str(body.get("label") or label))

    async def async_delete_read_key(self, token: str, key_id: str) -> None:
        """Widerrufe einen Schlüssel per Sitzung; ein unbekannter gilt als erledigt."""
        with contextlib.suppress(CannotConnect):
            await self._request("DELETE", f"/read-keys/{key_id}", token=token)

    async def async_logout(self, token: str) -> None:
        """Gib die Sitzung frei (das Gerät erlaubt nur 4 gleichzeitig)."""
        with contextlib.suppress(CannotConnect):
            await self._request("POST", "/logout", token=token)

    # ------------------------------------------------------------------
    # Mit Lese-Schlüssel (laufender Betrieb)
    # ------------------------------------------------------------------

    async def async_revoke_own_read_key(self) -> None:
        """Widerrufe den eigenen Schlüssel (`DELETE /read-keys/self`)."""
        status, _, _ = await self._request("DELETE", "/read-keys/self", use_key=True)
        if status == 401:
            raise InvalidReadKey
        if status not in (200, 204):
            raise CannotConnect(f"Schlüssel widerrufen: HTTP {status}")

    async def _get_with_key(self, path: str) -> Any:
        status, body, _ = await self._request("GET", path, use_key=True)
        if status == 401:
            raise InvalidReadKey
        if status == 429:
            raise TooManyAttempts
        if status == 204:
            return None
        if status != 200:
            raise CannotConnect(f"{path}: HTTP {status}")
        return body

    async def async_get_catalog(self) -> Catalog:
        """Lies den Katalog `GET /datapoints`."""
        body = await self._get_with_key("/datapoints")
        catalog = Catalog()
        if not isinstance(body, dict):
            return catalog
        for raw in body.get("channels") or []:
            if isinstance(raw, dict) and isinstance(raw.get("key"), str):
                catalog.channels[raw["key"]] = str(raw.get("name") or "")
        for raw in body.get("datapoints") or []:
            if isinstance(raw, dict) and (dp := _parse_datapoint(raw)) is not None:
                catalog.datapoints[dp.key] = dp
        return catalog

    async def async_get_readings(self) -> dict[str, float]:
        """Lies die aktuellen Werte `GET /readings` (fertig skaliert)."""
        body = await self._get_with_key("/readings")
        values: dict[str, float] = {}
        if not isinstance(body, list):
            return values
        for item in body:
            if not isinstance(item, dict):
                continue
            key = item.get("datapointKey")
            value = item.get("value")
            if (
                isinstance(key, str)
                and isinstance(value, (int, float))
                and not isinstance(value, bool)
            ):
                values[key] = value
        return values
