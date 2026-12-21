"""Konstanten der HausMeter-Integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "hausmeter"
MANUFACTURER: Final = "Christians Technikshop"

DEFAULT_PORT: Final = 80

# Schlüssel im Konfigurationseintrag. Das Geräte-Passwort wird nie gespeichert.
CONF_READ_KEY: Final = "read_key"
CONF_READ_KEY_ID: Final = "read_key_id"
# Name des eigenen Lese-Schlüssels am Gerät (höchstens 32 Zeichen).
READ_KEY_LABEL: Final = "Home Assistant"
READ_KEY_LABEL_MAX: Final = 32
CONF_DEVICE_TYPE: Final = "device_type"
CONF_SERIAL: Final = "serial"

# Der Cloud-Weg ist vorbereitet, aber noch nicht gebaut. Solange dies False
# ist, führt der Einrichtungsdialog direkt in den lokalen Weg.
CLOUD_ENABLED: Final = False

# Abfragetakt: Stromzähler liefern sekündlich neue Telegramme, Wärmezähler
# werden von der Firmware selbst im Stunden-Takt ausgelesen.
SCAN_INTERVAL_ELECTRICITY: Final = timedelta(seconds=10)
SCAN_INTERVAL_HEAT: Final = timedelta(seconds=60)
# So oft wird der Katalog (/datapoints) neu geladen, auch ohne Anlass.
CATALOG_REFRESH: Final = timedelta(minutes=5)

# Zeroconf-Dienst, den die Firmware ankündigt; TXT-Einträge: type, serial, fw,
# setup (1 = noch kein Geräte-Passwort), api, product.
ZEROCONF_TYPE: Final = "_hausmeter._tcp.local."
SUPPORTED_API: Final = "1"

# Kanal 0 ist der Zähler am Lesekopf selbst; weitere Kanäle (Zusatzmodul)
# werden Kindgeräte mit der Kennung `<Geräte-Kennung>_<Kanal>`.
MAIN_CHANNEL: Final = "ch0"

# Reparaturhinweise je Konfigurationseintrag: `<Schlüssel>_<entry_id>`.
ISSUE_FIRMWARE_TOO_OLD: Final = "firmware_too_old"
ISSUE_UNSUPPORTED_API: Final = "unsupported_api"


def issue_id(kind: str, entry_id: str) -> str:
    """Kennung eines Reparaturhinweises für einen Eintrag."""
    return f"{kind}_{entry_id}"


def device_unique_id(device_type: str, serial: str) -> str:
    """Bilde die Geräte-Kennung `<deviceType>_<serialNumber>`.

    Dieselbe Kennung verwendet später der Cloud-Weg, damit ein Gerät in
    Home Assistant nicht doppelt erscheint.
    """
    return f"{device_type}_{serial}"
