"""Einrichtungsdialog gegen ein echtes Gerät nachspielen und mitschneiden.

Spielt dieselben Anfragen ab wie der Einrichtungsdialog der Integration:

1. `GET /status` ohne Anmeldung → 401 mit Identität
2. `POST /login` mit dem Geräte-Passwort → Sitzungs-Cookie
3. `GET /read-keys` → Anzahl der vorhandenen Schlüssel (ohne Namen)
4. `POST /read-keys` → eigener Schlüssel „Mitschnitt“, vom Gerät erzeugt;
   vorhandene Schlüssel bleiben unberührt
5. `GET /status` mit Sitzung (nur zur Information)
6. `POST /logout`, danach Gegenprobe: die alte Sitzung muss abgelehnt werden
7. `GET /datapoints` und `GET /readings` mit `Authorization: Bearer`
8. Gegenprobe mit falschem Schlüssel → 401
9. `DELETE /read-keys/self` → der Mitschnitt-Schlüssel wird wieder widerrufen

Aufruf (aus dem Wurzelordner des Repositorys, Testumgebung aktiv):

    python scripts/record_device.py 192.168.1.50 --out ~/hausmeter-mitschnitt

Das Passwort wird abgefragt (nicht als Argument, damit es nicht im
Shell-Verlauf landet) und nirgends gespeichert. Ins Ausgabeverzeichnis
kommen:

- `raw/` – Antworten wie empfangen, ohne Cookie, Passwort und Schlüssel.
  Enthält echte Serien- und Zählernummern: nicht weitergeben.
- `anonymized/` – Seriennummer, Gerätename, Hostname und alle Textwerte des
  Katalogs ersetzt; geeignet für `tests/fixtures`.
- `report.txt` – Ablauf mit Statuscodes und Prüfergebnissen.

Das Skript belegt kurz einen Platz für Lese-Schlüssel und gibt ihn am Ende
wieder frei. Andere Schlüssel, etwa der von Home Assistant, bleiben gültig.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import datetime as dt
import getpass
import json
from pathlib import Path
import re
import secrets
import sys
from typing import Any

import aiohttp

SESSION_COOKIE = "cts_session"
TIMEOUT = aiohttp.ClientTimeout(total=15)

# Felder aus /status (mit Sitzung), die etwas über das Heimnetz verraten und
# deshalb auch im Rohmitschnitt nicht gespeichert werden.
_NETWORK_FIELD = re.compile(r"ip|ssid|mac|gateway|dns|mask|host|mqtt|cloud", re.I)
# Textwerte, die ohne Bedenken stehen bleiben dürfen (Herstellerkürzel).
_KEEP_TEXT_OBIS = {"manufacturer"}

FAKE_SERIAL = "000000000001"
FAKE_NAME = "HausMeter Test"
FAKE_MDNS = "hausmeter-test.local"


class Recorder:
    """Sammelt Antworten und Prüfergebnisse."""

    def __init__(self, out: Path) -> None:
        """Lege das Ausgabeverzeichnis an."""
        self.out = out
        self.raw: dict[str, Any] = {}
        self.lines: list[str] = []
        self.failures = 0
        (out / "raw").mkdir(parents=True, exist_ok=True)
        (out / "anonymized").mkdir(parents=True, exist_ok=True)

    def log(self, text: str) -> None:
        """Zeile ausgeben und für den Bericht merken."""
        print(text)
        self.lines.append(text)

    def check(self, ok: bool, text: str) -> bool:
        """Prüfergebnis festhalten."""
        self.log(f"  [{'ok' if ok else 'FEHLER'}] {text}")
        if not ok:
            self.failures += 1
        return ok

    def store(self, name: str, status: int, body: Any, headers: dict[str, str]) -> None:
        """Antwort für den Rohmitschnitt merken."""
        self.raw[name] = {"status": status, "headers": headers, "body": body}

    def write(self, anonymized: dict[str, Any]) -> None:
        """Mitschnitt und Bericht schreiben."""
        for name, entry in self.raw.items():
            _dump(self.out / "raw" / f"{name}.json", entry)
        for name, body in anonymized.items():
            _dump(self.out / "anonymized" / f"{name}.json", body)
        (self.out / "report.txt").write_text("\n".join(self.lines) + "\n", "utf-8")


def _dump(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", "utf-8")


def _safe_headers(resp: aiohttp.ClientResponse) -> dict[str, str]:
    """Antwort-Header ohne Cookie-Werte."""
    headers: dict[str, str] = {}
    for key, value in resp.headers.items():
        headers[key] = (
            re.sub(r"=([^;]*)", "=<entfernt>", value, count=1)
            if key.lower() == "set-cookie"
            else value
        )
    return headers


async def _request(
    session: aiohttp.ClientSession,
    base: str,
    method: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    token: str | None = None,
    key: str | None = None,
) -> tuple[int, Any, aiohttp.ClientResponse]:
    """Eine Anfrage, aufgebaut wie im Client der Integration."""
    headers: dict[str, str] = {}
    if token is not None:
        headers["Cookie"] = f"{SESSION_COOKIE}={token}"
    if key is not None:
        headers["Authorization"] = f"Bearer {key}"
    async with session.request(
        method,
        f"{base}{path}",
        json=json_body,
        headers=headers,
        timeout=TIMEOUT,
        allow_redirects=False,
    ) as resp:
        text = await resp.text()
        body: Any = None
        if text:
            try:
                body = json.loads(text)
            except ValueError:
                body = {"_text": text[:2000]}
        return resp.status, body, resp


def anonymize(raw: dict[str, Any]) -> dict[str, Any]:
    """Echte Kennungen aus den Antworten entfernen."""
    result: dict[str, Any] = {}

    identity = copy.deepcopy(raw.get("status_401", {}).get("body"))
    if isinstance(identity, dict):
        if identity.get("serialNumber"):
            identity["serialNumber"] = FAKE_SERIAL
        if identity.get("dev"):
            identity["dev"] = FAKE_NAME
        if identity.get("mdns"):
            identity["mdns"] = FAKE_MDNS
        # Entwicklungsstände tragen einen Commit-Hash: X.Y.Z-dev.g<hash>.
        if isinstance(identity.get("fwVersion"), str):
            identity["fwVersion"] = re.sub(
                r"\.g[0-9a-f]+$", ".g0000000", identity["fwVersion"]
            )
        result["status_401"] = identity

    catalog = copy.deepcopy(raw.get("datapoints", {}).get("body"))
    if isinstance(catalog, dict):
        for number, dp in enumerate(catalog.get("datapoints") or [], start=1):
            if (
                isinstance(dp, dict)
                and dp.get("type") == "string"
                and dp.get("obis") not in _KEEP_TEXT_OBIS
            ):
                dp["value"] = f"anonymisiert-{number}"
        result["datapoints"] = catalog

    # /readings enthält nur Schlüssel und Zahlen; Zählerstände verraten
    # keinen Anschluss. Trotzdem nur die beiden Felder übernehmen.
    readings = raw.get("readings", {}).get("body")
    if isinstance(readings, list):
        result["readings"] = [
            {"datapointKey": item.get("datapointKey"), "value": item.get("value")}
            for item in readings
            if isinstance(item, dict)
        ]
    return result


async def run(  # noqa: PLR0915 – Ablauf bewusst am Stück
    host: str, port: int, password: str, rec: Recorder
) -> None:
    """Ablauf des Einrichtungsdialogs."""
    bracketed = f"[{host}]" if ":" in host and not host.startswith("[") else host
    base = f"http://{bracketed}:{port}/api/v1"
    rec.log(f"Gerät: {base}  ({dt.datetime.now().isoformat(timespec='seconds')})")

    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as session:
        # 1. Identität ohne Anmeldung
        rec.log("1. GET /status ohne Anmeldung")
        status, body, resp = await _request(session, base, "GET", "/status")
        rec.store("status_401", status, body, _safe_headers(resp))
        rec.check(status == 401, f"HTTP {status} (erwartet 401)")
        body = body if isinstance(body, dict) else {}
        rec.check("setupRequired" in body, "Feld setupRequired vorhanden")
        for field in ("dev", "product", "deviceType", "serialNumber", "fwVersion"):
            rec.check(
                bool(body.get(field)),
                f"Feld {field}: {'vorhanden' if body.get(field) else 'fehlt'}",
            )
        rec.log(f"  Felder im 401: {', '.join(sorted(body))}")
        if body.get("setupRequired"):
            rec.log(
                "  Gerät ist noch im Einrichtungszustand – erst Passwort am Gerät setzen."
            )
            return

        # 2. Anmeldung
        rec.log("2. POST /login")
        status, _, resp = await _request(
            session, base, "POST", "/login", json_body={"password": password}
        )
        rec.store("login", status, None, _safe_headers(resp))
        morsel = resp.cookies.get(SESSION_COOKIE)
        token = morsel.value if morsel is not None else None
        if not rec.check(
            status == 200 and bool(token),
            f"HTTP {status}, Cookie {'erhalten' if token else 'fehlt'}",
        ):
            if status == 401:
                rec.log("  Passwort falsch.")
            if status == 429:
                rec.log("  Gesperrt (5 Fehlversuche), 60 s warten.")
            return

        try:
            # 3. Vorhandene Schlüssel (nur die Anzahl, Namen sind privat)
            rec.log("3. GET /read-keys (nur Anzahl)")
            status, body, resp = await _request(
                session, base, "GET", "/read-keys", token=token
            )
            keys = body.get("keys") if isinstance(body, dict) else None
            rec.store(
                "read_keys_list",
                status,
                {
                    "max": body.get("max") if isinstance(body, dict) else None,
                    "count": len(keys) if isinstance(keys, list) else None,
                },
                _safe_headers(resp),
            )
            rec.check(
                status == 200 and isinstance(keys, list),
                f"HTTP {status}, {len(keys) if isinstance(keys, list) else '-'} Schlüssel",
            )

            # 4. Eigenen Schlüssel anlegen
            rec.log("4. POST /read-keys")
            read_key: str | None = None
            status, body, resp = await _request(
                session,
                base,
                "POST",
                "/read-keys",
                json_body={"current": password, "label": "Mitschnitt"},
                token=token,
            )
            if isinstance(body, dict):
                read_key = body.get("key") if isinstance(body.get("key"), str) else None
                rec.store(
                    "read_keys_create",
                    status,
                    {k: v for k, v in body.items() if k != "key"},
                    _safe_headers(resp),
                )
            if not rec.check(
                status in (200, 201) and bool(read_key),
                f"HTTP {status} (erwartet 201 mit key)",
            ):
                return

            # 5. Voller /status (nur zur Information, ohne Netzwerkfelder)
            rec.log("5. GET /status mit Sitzung")
            status, body, resp = await _request(
                session, base, "GET", "/status", token=token
            )
            if isinstance(body, dict):
                body = {k: v for k, v in body.items() if not _NETWORK_FIELD.search(k)}
            rec.store("status_session", status, body, _safe_headers(resp))
            rec.check(status == 200, f"HTTP {status}")
            if isinstance(body, dict):
                rec.log(
                    f"  fw={body.get('fw')!r} product={body.get('product')!r} productId={body.get('productId')!r}"
                )
        finally:
            # 6. Abmelden
            rec.log("6. POST /logout")
            status, _, resp = await _request(
                session, base, "POST", "/logout", token=token
            )
            rec.store("logout", status, None, _safe_headers(resp))
            rec.check(status in (200, 204), f"HTTP {status}")
            status, _, _ = await _request(session, base, "GET", "/config", token=token)
            rec.check(status == 401, f"alte Sitzung abgelehnt (HTTP {status})")

        # 7. Laufender Betrieb mit Bearer
        rec.log("7. GET /datapoints und /readings mit Bearer")
        status, body, resp = await _request(
            session, base, "GET", "/datapoints", key=read_key
        )
        rec.store("datapoints", status, body, _safe_headers(resp))
        rec.check(
            status == 200 and isinstance(body, dict), f"/datapoints HTTP {status}"
        )
        if isinstance(body, dict):
            dps = body.get("datapoints") or []
            rec.log(
                f"  v={body.get('v')} Kanäle={len(body.get('channels') or [])} Datenpunkte={len(dps)}"
            )
            for dp in dps:
                if isinstance(dp, dict):
                    rec.log(
                        f"    {dp.get('key')!s:32} role={dp.get('role')} u={dp.get('u')} unit={dp.get('unit')} type={dp.get('type', 'number')}"
                    )
        status, body, resp = await _request(
            session, base, "GET", "/readings", key=read_key
        )
        rec.store("readings", status, body, _safe_headers(resp))
        rec.check(
            status == 200 and isinstance(body, list),
            f"/readings HTTP {status}, {len(body) if isinstance(body, list) else '-'} Werte",
        )

        # 8. Falscher Schlüssel
        rec.log("8. Gegenprobe mit falschem Schlüssel")
        status, _, _ = await _request(
            session, base, "GET", "/readings", key="falsch-" + secrets.token_urlsafe(8)
        )
        rec.check(status == 401, f"HTTP {status} (erwartet 401)")

        # 9. Eigenen Schlüssel wieder widerrufen
        rec.log("9. DELETE /read-keys/self")
        status, _, _ = await _request(
            session, base, "DELETE", "/read-keys/self", key=read_key
        )
        rec.check(status in (200, 204), f"HTTP {status}")
        status, _, _ = await _request(session, base, "GET", "/readings", key=read_key)
        rec.check(status == 401, f"widerrufener Schlüssel abgelehnt (HTTP {status})")


def main() -> int:
    """Einstieg."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("host", help="IP-Adresse oder Hostname des Geräts")
    parser.add_argument("--port", type=int, default=80)
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Ausgabeverzeichnis (außerhalb des Repositorys)",
    )
    args = parser.parse_args()

    out = args.out.expanduser() / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    password = getpass.getpass("Geräte-Passwort: ")
    rec = Recorder(out)
    try:
        asyncio.run(run(args.host, args.port, password, rec))
    except (aiohttp.ClientError, TimeoutError) as err:
        rec.check(False, f"Verbindung: {err or type(err).__name__}")
    finally:
        rec.write(anonymize(rec.raw))
    rec.log(f"Mitschnitt: {out}  –  {rec.failures} Fehler")
    (out / "report.txt").write_text("\n".join(rec.lines) + "\n", "utf-8")
    return 1 if rec.failures else 0


if __name__ == "__main__":
    sys.exit(main())
