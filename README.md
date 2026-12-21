# HausMeter für Home Assistant

[![Marketplace](https://img.shields.io/badge/Marketplace-Custom-1aa84f.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=ChristiansTech-blog&repository=ha-hausmeter&category=integration)
[![Release](https://img.shields.io/github/v/release/ChristiansTech-blog/ha-hausmeter?display_name=tag&sort=semver)](https://github.com/ChristiansTech-blog/ha-hausmeter/releases)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.10%2B-41BDF5.svg)](https://www.home-assistant.io/)
[![Validate](https://github.com/ChristiansTech-blog/ha-hausmeter/actions/workflows/validate.yml/badge.svg)](https://github.com/ChristiansTech-blog/ha-hausmeter/actions/workflows/validate.yml)
[![Tests](https://github.com/ChristiansTech-blog/ha-hausmeter/actions/workflows/tests.yml/badge.svg)](https://github.com/ChristiansTech-blog/ha-hausmeter/actions/workflows/tests.yml)
[![Lizenz](https://img.shields.io/github/license/ChristiansTech-blog/ha-hausmeter)](LICENSE)

Liest die WiFi-IR-Leseköpfe von **Christians Technikshop** für Strom- und
Wärmezähler direkt im Heimnetz aus – ohne MQTT, ohne Broker, ohne Kopieren und
Einfügen. Home Assistant findet die Geräte von selbst; zum Verbinden genügt das
Geräte-Passwort.

HausMeter ist eine Marke von Christians Technikshop.

> **Stand: Entwicklung (0.1.0).** An einem echten Lesekopf (Strom, Firmware
> 0.8.0 in Entwicklung) geprüft: Entdeckung, Einrichtung mit Passwort,
> Ersetzen des Lese-Schlüssels, erneute Anmeldung, Diagnose. Noch **nicht** an
> einem echten Zähler geprüft: Sensoren und Werte sind bisher nur gegen eine
> Gerätesimulation getestet.

**Voraussetzung:** Lesekopf-Firmware **0.8.0** oder neuer (die erste Version
nach 0.7.0; sie erscheint demnächst). Ältere Firmware lässt sich nicht
einrichten. Home Assistant meldet dann „Firmware zu alt“. Aktualisieren
lässt sich die Firmware in der Web-Oberfläche des Lesekopfs.

## Einrichtung

1. **Integration installieren** – einmalig über den Home-Assistant-Marketplace
   (Einstellungen → Marketplace → „HausMeter“ suchen → Installieren), danach
   Home Assistant neu starten. Solange HausMeter noch nicht im Katalog steht,
   bindet dieser Knopf das Repository in deinen Marketplace ein:

   [![HausMeter im Marketplace öffnen](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=ChristiansTech-blog&repository=ha-hausmeter&category=integration)
2. **Gerät wird entdeckt** – unter *Einstellungen → Geräte & Dienste*
   erscheint „Entdeckt: HausMeter …“. Auf **Hinzufügen** klicken.
3. **Geräte-Passwort eingeben** – das Passwort, mit dem du dich an der
   Web-Oberfläche des Lesekopfs anmeldest.
4. **Fertig** – Zählerstände, Leistung und (je nach Zähler) Spannungen,
   Ströme oder Wärmewerte erscheinen als Sensoren und lassen sich direkt im
   Energie-Dashboard verwenden.

Wird das Gerät nicht entdeckt (z. B. Home Assistant im Docker-Container ohne
mDNS): *Einstellungen → Geräte & Dienste → Integration hinzufügen →
HausMeter* und die IP-Adresse des Lesekopfs eintragen. Oder direkt:

[![HausMeter hinzufügen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=hausmeter)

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

## Anwendungsfälle

- **Energie-Dashboard:** Netzbezug und Einspeisung direkt vom Stromzähler,
  ohne Zwischenzähler und ohne Cloud. Zusammen mit einer PV-Anlage ergibt das
  Eigenverbrauch und Autarkiegrad.
- **Überschuss nutzen:** Verbraucher wie Wallbox, Heizstab oder Spülmaschine
  einschalten, wenn gerade ins Netz eingespeist wird.
- **Grundlast finden:** Die Wirkleistung nachts zeigt, was dauerhaft läuft.
  Die Werte je Phase zeigen, auf welcher Phase.
- **Monats- und Jahresverbrauch:** Strom und Wärme je Monat oder
  Abrechnungszeitraum, z. B. für die Nebenkostenabrechnung.
- **Wärme beobachten:** Wärmeleistung, Vor- und Rücklauftemperatur und
  Durchfluss zeigen, wann und wie die Heizung arbeitet.
- **Ausfall bemerken:** Eine Nachricht, wenn der Lesekopf keine Werte mehr
  liefert, etwa weil er vom Zähler abgefallen ist.

## Beispiele

Die Entitäts-IDs unten sind Beispiele. Die echten stehen unter
*Einstellungen → Geräte & Dienste → HausMeter → Gerät*.

### Energie-Dashboard einrichten

*Einstellungen → Dashboards → Energie → Stromnetz hinzufügen*:

- **Netzbezug:** Sensor „Bezug gesamt“ (bei Zweitarifzählern „Bezug Tarif 1“
  und „Bezug Tarif 2“ einzeln)
- **Netzeinspeisung:** Sensor „Einspeisung gesamt“

Die Zählerstände liefert das Gerät in Wh. Home Assistant zeigt sie in kWh an,
die Statistik bleibt dabei durchgehend.

### Verbrauch je Monat

*Einstellungen → Geräte & Dienste → Helfer → Helfer erstellen →
Verbrauchszähler*: als Eingangssensor „Bezug gesamt“ (oder „Wärmemenge“)
wählen, Zyklus „Monatlich“. Der Helfer zählt ab Monatsanfang und setzt sich
selbst zurück.

### Überschuss: Verbraucher einschalten

Bei den meisten Stromzählern ist die Wirkleistung bei Einspeisung negativ.
Ob das für deinen Zähler gilt, zeigt der Verlauf von „Wirkleistung“ an einem
sonnigen Mittag.

```yaml
alias: Heizstab bei Überschuss einschalten
description: Wird 10 Minuten lang mehr als 2 kW eingespeist, Heizstab an.
triggers:
  - trigger: numeric_state
    entity_id: sensor.hausmeter_strom_active_power
    below: -2000
    for:
      minutes: 10
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.heizstab
mode: single
```

Ein zweiter Ablauf mit `above: -200` schaltet wieder aus. Der Abstand
zwischen beiden Schwellen verhindert, dass der Verbraucher bei wechselnder
Bewölkung ständig an- und ausgeht.

### Nachricht, wenn der Lesekopf keine Werte liefert

Fehlt ein aktueller Wert, wird der Sensor **nicht verfügbar** (siehe oben).
Darauf lässt sich direkt reagieren:

```yaml
alias: HausMeter liefert keine Werte
description: Nachricht, wenn der Zählerstand 30 Minuten nicht verfügbar ist.
triggers:
  - trigger: state
    entity_id: sensor.hausmeter_strom_energy_import
    to: unavailable
    for:
      minutes: 30
actions:
  - action: notify.notify
    data:
      title: HausMeter
      message: >-
        Der Lesekopf liefert seit 30 Minuten keine Werte. Sitzt er noch auf
        dem Zähler?
mode: single
```

Beim Wärmezähler die Frist an den eingestellten Abfragetakt anpassen. Bei
stündlicher Auslesung sind kurze Lücken normal.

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
