"""Gerätesimulation für die Tests.

Bildet das Verhalten der lokalen REST-API des Lesekopfs nach: Sitzung per
Cookie, Lese-Schlüssel per Bearer, Fehlercodes 401/403/409/429. Die Antworten
in tests/fixtures sind aus der API-Beschreibung abgeleitet, **nicht** an einem
echten Gerät aufgezeichnet.

Die Felder `deviceType`, `serialNumber`, `fwVersion` im 401 von /status und
den Dienst `_hausmeter._tcp` gibt es erst ab Firmware 0.8.0. Ältere Firmware
bildet `identity_ids=False` nach. Die Seriennummer ist die MAC-Adresse als
12 Hexziffern.

**Noch nicht in der Firmware:** eigene, benannte Lese-Schlüssel je Nutzer
(`POST/GET /read-keys`, `DELETE /read-keys/{id}`, `DELETE /read-keys/self`,
`readKeyCount` in `/config`). Der Simulator bildet die vorgeschlagene
Schnittstelle nach; `read_keys_supported=False` steht für Firmware ohne sie.
"""

from __future__ import annotations

import json
from pathlib import Path
import secrets
from typing import Any

from aiohttp import web

FIXTURES = Path(__file__).parent / "fixtures"

DEVICE_TYPES = {"strom": "cts_wifi_ir_smi_v32", "waerme": "cts_wifi_ir_wmz_v32"}
PRODUCTS = {"strom": "CTS WiFi IR SMI V32", "waerme": "CTS WiFi IR WMZ V32"}
MAX_READ_KEYS = 4


def load_fixture(name: str) -> Any:
    """Lies eine Antwort aus tests/fixtures."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class DeviceSimulator:
    """Ein simuliertes HausMeter-Gerät."""

    def __init__(self, kind: str = "strom", serial: str = "A1B2C3D4E5F6") -> None:
        """Lege das Gerät im eingerichteten Zustand an."""
        self.kind = kind
        self.device_type = DEVICE_TYPES[kind]
        self.serial = serial
        self.name = (
            "HausMeter Strom 1A2B" if kind == "strom" else "HausMeter Wärme 3C4D"
        )
        self.password: str | None = "geheim123"
        # id → {"key", "label"}; Schlüssel anderer Nutzer liegen hier mit.
        self.read_keys: dict[str, dict[str, str]] = {}
        self.read_keys_supported = True
        self.identity_ids = True
        self.firmware = "0.8.0"
        self.datapoints: dict[str, Any] = load_fixture(f"{kind}_datapoints.json")
        self.readings: list[dict[str, Any]] = load_fixture(f"{kind}_readings.json")
        self.sessions: set[str] = set()
        self.login_fails = 0
        self.key_fails = 0
        self.locked = False
        self.requests: list[str] = []

    # -- Hilfen ---------------------------------------------------------

    def add_read_key(self, label: str, key: str | None = None) -> tuple[str, str]:
        """Lege einen Schlüssel an wie die Firmware; gibt (id, key) zurück."""
        key_id = secrets.token_hex(4)
        key = key or secrets.token_urlsafe(32)
        self.read_keys[key_id] = {"key": key, "label": label}
        return key_id, key

    def key_id_of(self, key: str) -> str | None:
        """id eines Schlüssels oder None."""
        return next((i for i, k in self.read_keys.items() if k["key"] == key), None)

    @property
    def setup_required(self) -> bool:
        """Kein Passwort gesetzt."""
        return self.password is None

    def _session_ok(self, request: web.Request) -> bool:
        return request.cookies.get("cts_session") in self.sessions

    def _key_check(self, request: web.Request) -> web.Response | None:
        """Prüfung wie `guard_readings` in der Firmware."""
        if self._session_ok(request):
            return None
        auth = request.headers.get("Authorization", "")
        key = auth.removeprefix("Bearer ") if auth.startswith("Bearer ") else None
        if key is None:
            return web.json_response({"error": "Anmeldung erforderlich"}, status=401)
        if self.locked:
            return web.json_response({"error": "Zu viele Fehlversuche"}, status=429)
        if self.key_id_of(key) is None:
            self.key_fails += 1
            if self.key_fails >= 5:
                self.locked = True
            return web.json_response({"error": "Schluessel falsch"}, status=401)
        self.key_fails = 0
        return None

    # -- Routen ---------------------------------------------------------

    async def status(self, request: web.Request) -> web.Response:
        """`GET /status`: ohne Sitzung 401 mit Identität."""
        body: dict[str, Any] = {
            "error": "Anmeldung erforderlich",
            "dev": self.name,
            "product": PRODUCTS[self.kind],
            "setupRequired": self.setup_required,
            "mdns": "hausmeter-1a2b.local",
        }
        if self.identity_ids:
            body |= {
                "deviceType": self.device_type,
                "serialNumber": self.serial,
                "fwVersion": self.firmware,
            }
        if not self._session_ok(request):
            return web.json_response(body, status=401)
        return web.json_response({"dev": self.name})

    async def login(self, request: web.Request) -> web.Response:
        """`POST /login`."""
        if self.locked:
            return web.json_response({"error": "gesperrt"}, status=429)
        data = await request.json()
        expected = self.password if self.password is not None else "ETIKETT1"
        if data.get("password") != expected:
            self.login_fails += 1
            if self.login_fails >= 5:
                self.locked = True
            return web.json_response({"error": "Passwort falsch"}, status=401)
        self.login_fails = 0
        token = secrets.token_hex(16)
        self.sessions.add(token)
        resp = web.json_response({"ok": True})
        resp.set_cookie(
            "cts_session", token, httponly=True, samesite="Strict", path="/"
        )
        return resp

    async def logout(self, request: web.Request) -> web.Response:
        """`POST /logout`."""
        self.sessions.discard(request.cookies.get("cts_session", ""))
        return web.json_response({"ok": True})

    async def config(self, request: web.Request) -> web.Response:
        """`GET /config` (nur mit Sitzung)."""
        if not self._session_ok(request):
            return web.json_response({"error": "Anmeldung erforderlich"}, status=401)
        return web.json_response({"rev": 7, "readKeyCount": len(self.read_keys)})

    async def create_read_key(self, request: web.Request) -> web.Response:
        """`POST /read-keys` (vorgeschlagen, noch nicht in der Firmware)."""
        if not self.read_keys_supported:
            return web.Response(status=404)
        if not self._session_ok(request):
            return web.json_response({"error": "Anmeldung erforderlich"}, status=401)
        data = await request.json()
        label = data.get("label")
        if not isinstance(label, str) or not 1 <= len(label) <= 32:
            return web.json_response({"error": "Name ungueltig"}, status=400)
        if self.setup_required:
            return web.json_response({"error": "Erst Passwort setzen"}, status=409)
        if data.get("current") != self.password:
            return web.json_response({"error": "Passwort falsch"}, status=403)
        if len(self.read_keys) >= MAX_READ_KEYS:
            return web.json_response(
                {"error": "Alle Schluessel belegt", "code": "read_keys_full"},
                status=409,
            )
        key_id, key = self.add_read_key(label)
        return web.json_response(
            {"id": key_id, "label": label, "key": key, "created": 1766350000},
            status=201,
        )

    async def list_read_keys(self, request: web.Request) -> web.Response:
        """`GET /read-keys`: ohne die Schlüssel selbst."""
        if not self._session_ok(request):
            return web.json_response({"error": "Anmeldung erforderlich"}, status=401)
        keys = [{"id": i, "label": k["label"]} for i, k in self.read_keys.items()]
        return web.json_response({"max": MAX_READ_KEYS, "keys": keys})

    async def delete_read_key(self, request: web.Request) -> web.Response:
        """`DELETE /read-keys/{id}` (Sitzung) oder `/read-keys/self` (Schlüssel)."""
        key_id = request.match_info["key_id"]
        if key_id == "self":
            auth = request.headers.get("Authorization", "")
            own = self.key_id_of(auth.removeprefix("Bearer "))
            if own is None:
                return web.json_response({"error": "Schluessel falsch"}, status=401)
            del self.read_keys[own]
            return web.json_response({"ok": True})
        if not self._session_ok(request):
            return web.json_response({"error": "Anmeldung erforderlich"}, status=401)
        if self.read_keys.pop(key_id, None) is None:
            return web.json_response({"error": "Unbekannt"}, status=404)
        return web.json_response({"ok": True})

    async def datapoints_handler(self, request: web.Request) -> web.Response:
        """`GET /datapoints`."""
        if (denied := self._key_check(request)) is not None:
            return denied
        return web.json_response(self.datapoints)

    async def readings_handler(self, request: web.Request) -> web.Response:
        """`GET /readings`."""
        if (denied := self._key_check(request)) is not None:
            return denied
        return web.json_response(self.readings)

    def app(self) -> web.Application:
        """aiohttp-Anwendung mit den Routen der Firmware."""

        @web.middleware
        async def record(request: web.Request, handler: Any) -> web.StreamResponse:
            self.requests.append(f"{request.method} {request.path}")
            return await handler(request)

        app = web.Application(middlewares=[record])
        app.router.add_get("/api/v1/status", self.status)
        app.router.add_post("/api/v1/login", self.login)
        app.router.add_post("/api/v1/logout", self.logout)
        app.router.add_get("/api/v1/config", self.config)
        app.router.add_post("/api/v1/read-keys", self.create_read_key)
        app.router.add_get("/api/v1/read-keys", self.list_read_keys)
        app.router.add_delete("/api/v1/read-keys/{key_id}", self.delete_read_key)
        app.router.add_get("/api/v1/datapoints", self.datapoints_handler)
        app.router.add_get("/api/v1/readings", self.readings_handler)
        return app
