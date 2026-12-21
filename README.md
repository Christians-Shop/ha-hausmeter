# HausMeter für Home Assistant

Liest die WiFi-IR-Leseköpfe von **Christians Technikshop** für Strom- und
Wärmezähler direkt im Heimnetz aus – ohne MQTT, ohne Broker, ohne Kopieren und
Einfügen. Home Assistant findet die Geräte von selbst; zum Verbinden genügt das
Geräte-Passwort.

HausMeter ist eine Marke von Christians Technikshop.

> **Stand: Entwicklung (0.1.0).** Getestet gegen eine Gerätesimulation, noch
> nicht gegen ein echtes Gerät. Die automatische Entdeckung braucht eine
> Firmware, die den Dienst `_hausmeter._tcp` ankündigt (in Arbeit).

## Einrichtung

1. **Integration installieren** – einmalig über den Home-Assistant-Marketplace
   (Einstellungen → Marketplace → „HausMeter“ suchen → Installieren), danach
   Home Assistant neu starten.
   <!-- Bis zur Aufnahme in den Katalog: Repository über den Link
   „Zum Marketplace hinzufügen“ (marketplace_repository) einbinden. -->
2. **Gerät wird entdeckt** – unter *Einstellungen → Geräte & Dienste*
   erscheint „Entdeckt: HausMeter …“. Auf **Hinzufügen** klicken.
3. **Geräte-Passwort eingeben** – das Passwort, mit dem du dich an der
   Web-Oberfläche des Lesekopfs anmeldest.
4. **Fertig** – Zählerstände, Leistung und (je nach Zähler) Spannungen,
   Ströme oder Wärmewerte erscheinen als Sensoren und lassen sich direkt im
   Energie-Dashboard verwenden.

Wird das Gerät nicht entdeckt (z. B. Home Assistant im Docker-Container ohne
mDNS): *Einstellungen → Geräte & Dienste → Integration hinzufügen →
HausMeter* und die IP-Adresse des Lesekopfs eintragen.

### Was beim Verbinden passiert

Home Assistant meldet sich einmal mit dem Geräte-Passwort an und legt damit
einen zufälligen **Lese-Schlüssel** an. Gespeichert wird nur dieser Schlüssel,
nicht das Passwort. Der Schlüssel erlaubt nur das Lesen von Zählerständen und
aktuellen Werten.

Ein Gerät hat genau **einen** Lese-Schlüssel. Ist schon einer eingerichtet
(z. B. für ein eigenes Skript), fragt Home Assistant vor dem Ersetzen nach.
Wird der Schlüssel später in der Web-Oberfläche geändert, meldet Home Assistant
„Erneut authentifizieren“ – dann einfach wieder das Passwort eingeben.

Ein Lesekopf, der noch nicht eingerichtet ist (kein Geräte-Passwort), wird
erkannt; Home Assistant bittet dann, ihn zuerst über seine Web-Oberfläche
einzurichten.

## Unterstützte Geräte

| Gerät | Zähler | Abfrage |
|---|---|---|
| WiFi-IR-Lesekopf Strom | SML-Stromzähler (moderne Messeinrichtung) | alle 10 s |
| WiFi-IR-Lesekopf Wärme | Wärmemengenzähler (M-Bus, IEC 62056-21) | alle 60 s; der Lesekopf liest den Zähler selbst in seinem eingestellten Takt aus |

Ein zweiter Zähler am Zusatzmodul erscheint als eigenes (Kind-)Gerät. Wird
das Zusatzmodul dauerhaft entfernt, lässt sich das Kindgerät unter
*Geräte & Dienste → HausMeter → Gerät → ⋮ → Löschen* entfernen. Das geht
erst, wenn der Lesekopf den Kanal nicht mehr meldet. Automatisch löscht die
Integration nichts, denn nach einem Neustart des Lesekopfs fehlen die Kanäle
kurz, bis die ersten Telegramme da sind.

## Sensoren

Welche Sensoren es gibt, bestimmt der Zähler – die Integration legt an, was
der Lesekopf in seinem Katalog meldet, auch wenn ein Wert erst später
dazukommt.

- **Strom:** Bezug/Einspeisung gesamt und je Tarif (kWh), Wirkleistung
  gesamt und je Phase (W), Spannung (V), Strom (A), Netzfrequenz (Hz),
  Leistungsfaktor; Blindgrößen und Phasenwinkel standardmäßig ausgeblendet.
- **Wärme:** Wärmemenge (kWh), Wärmeleistung (W), Volumen (m³), Durchfluss
  (m³/h), Vor- und Rücklauftemperatur (°C), Temperaturdifferenz (K).
- **Diagnose:** Textangaben des Zählers (z. B. Geräte-ID, Hersteller).

Liegt kein aktueller Wert vor (Lesekopf abgefallen, Wärmezähler-Auslesung
überfällig), werden die Sensoren **nicht verfügbar** – es werden keine alten
Zahlen als aktuell angezeigt.

## Bekannte Grenzen

- Nur lokaler Zugriff; ein Weg über das HausMeter-Konto (Cloud) ist geplant.
- Die Integration konfiguriert das Gerät nicht (außer dem Lese-Schlüssel) und
  löst keine Wärmezähler-Auslesung aus.
- Kein MQTT – wer MQTT nutzen will, stellt es in der Web-Oberfläche des
  Lesekopfs ein.
- Ein Wärmezähler mit Abfragetakt „nur auf Anforderung“ wird 15 Minuten nach
  einer Auslesung als nicht verfügbar angezeigt.

## Fehlersuche

- **Nicht entdeckt:** Lesekopf und Home Assistant im selben Netz? mDNS im
  Router/Container erlaubt? Sonst IP-Adresse manuell eintragen.
- **„Zu viele Fehlversuche“:** Der Lesekopf sperrt nach 5 falschen
  Passwörtern eine Minute lang.
- **Sensoren nicht verfügbar:** In der Web-Oberfläche des Lesekopfs unter
  Diagnose nachsehen, ob er Telegramme vom Zähler empfängt.
- **Reparaturhinweis „Firmware aktualisieren“:** Der Lesekopf meldet seinen
  Gerätetyp und seine Seriennummer nicht mehr (ältere Firmware). Die Werte
  kommen weiter an. Firmware über die Web-Oberfläche aktualisieren.
- **Reparaturhinweis „Integration aktualisieren“:** Die Firmware spricht
  eine neuere Version der Schnittstelle. Integration aktualisieren und Home
  Assistant neu starten.
- **Diagnosedaten:** *Geräte & Dienste → HausMeter → ⋮ → Diagnose
  herunterladen* (ohne Lese-Schlüssel).

## Entfernen

*Einstellungen → Geräte & Dienste → HausMeter → ⋮ → Löschen*, danach im
Marketplace deinstallieren. Der Lese-Schlüssel bleibt auf dem Gerät stehen und
lässt sich in dessen Web-Oberfläche löschen.

## Entwicklung

```bash
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt
.venv/bin/pytest -q
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

Die Tests laufen gegen eine Gerätesimulation (`tests/simulator.py`), die die
lokale REST-API des Lesekopfs nachbildet.

## Lizenz

Apache-2.0, siehe [LICENSE](LICENSE).
