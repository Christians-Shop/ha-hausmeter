"""Konstanten der HausMeter-Integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "hausmeter"
MANUFACTURER: Final = "Christians Technikshop"

DEFAULT_PORT: Final = 80

# Schlüssel im Konfigurationseintrag. Das Geräte-Passwort wird nie gespeichert.
CONF_READ_KEY: Final = "read_key"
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


def device_unique_id(device_type: str, serial: str) -> str:
    """Bilde die Geräte-Kennung `<deviceType>_<serialNumber>`.

    Dieselbe Kennung verwendet später der Cloud-Weg, damit ein Gerät in
    Home Assistant nicht doppelt erscheint.
    """
    return f"{device_type}_{serial}"
