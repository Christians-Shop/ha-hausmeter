"""Gerätesimulation für die Tests.

Bildet das Verhalten der lokalen REST-API des Lesekopfs nach: Sitzung per
Cookie, Lese-Schlüssel per Bearer, Fehlercodes 401/403/409/429. Die Antworten
in tests/fixtures sind aus der API-Beschreibung abgeleitet, **nicht** an einem
echten Gerät aufgezeichnet.

Die Felder `deviceType`, `serialNumber`, `fwVersion` im 401 von /status und
den Dienst `_hausmeter._tcp` gibt es erst ab Firmware 0.8.0. Ältere Firmware
bildet `identity_ids=False` nach. Die Seriennummer ist die MAC-Adresse als
12 Hexziffern.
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
KEY_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")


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
        self.read_key: str | None = None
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
        if self.read_key is None or key != self.read_key:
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
        return web.json_response({"rev": 7, "readKeySet": self.read_key is not None})

    async def set_read_key(self, request: web.Request) -> web.Response:
        """`POST /read-key`."""
        if not self._session_ok(request):
            return web.json_response({"error": "Anmeldung erforderlich"}, status=401)
        data = await request.json()
        key = data.get("key", "")
        if key == "":
            self.read_key = None
            return web.json_response({"ok": True})
        if not 8 <= len(key) <= 64 or not set(key) <= KEY_CHARS or key == self.password:
            return web.json_response({"error": "Schluessel ungueltig"}, status=400)
        if self.setup_required:
            return web.json_response({"error": "Erst Passwort setzen"}, status=409)
        if data.get("current") != self.password:
            return web.json_response({"error": "Passwort falsch"}, status=403)
        self.read_key = key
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
        app.router.add_post("/api/v1/read-key", self.set_read_key)
        app.router.add_get("/api/v1/datapoints", self.datapoints_handler)
        app.router.add_get("/api/v1/readings", self.readings_handler)
        return app
