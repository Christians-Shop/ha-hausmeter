# HausMeter für Home Assistant

[![Validate](https://img.shields.io/github/actions/workflow/status/Christians-Shop/ha-hausmeter/validate.yml?branch=main&label=Validate&logo=github)](https://github.com/Christians-Shop/ha-hausmeter/actions/workflows/validate.yml)
[![Tests](https://img.shields.io/github/actions/workflow/status/Christians-Shop/ha-hausmeter/tests.yml?branch=main&label=Tests&logo=github)](https://github.com/Christians-Shop/ha-hausmeter/actions/workflows/tests.yml)
[![release](https://img.shields.io/github/v/release/Christians-Shop/ha-hausmeter?display_name=tag&sort=semver)](https://github.com/Christians-Shop/ha-hausmeter/releases)
[![Marketplace](https://img.shields.io/badge/Marketplace-Custom-41BDF5.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Christians-Shop&repository=ha-hausmeter&category=integration)

Die Integration **HausMeter** bringt die WiFi-IR-Leseköpfe von
[Christians Technikshop](https://www.christians-shop.de) für Strom- und
Wärmezähler in Home Assistant. Der Lesekopf sitzt auf der optischen
Schnittstelle des Zählers und stellt Zählerstände und aktuelle Werte im
Heimnetz bereit. Home Assistant findet ihn von selbst, zum Verbinden genügt das
Geräte-Passwort. Es braucht kein MQTT, keinen Broker und keine Cloud.

HausMeter ist eine Marke von Christians Technikshop.

> [!NOTE]
> **Stand: Entwicklung (0.1.0).** Die Leseköpfe mit HausMeter-Firmware kommen
> in Kürze in den Handel. An echten Leseköpfen geprüft: Entdeckung,
> Einrichtung, Ersetzen des Lese-Schlüssels, erneute Anmeldung, Diagnose und
> die Sensoren von Wärmezählern (drei Zähler über M-Bus, einer davon am
> Zusatzmodul). Die Sensoren für **Stromzähler** sind bisher nur gegen eine
> Gerätesimulation getestet.

## Anwendungsfälle

- **Energie-Dashboard:** Netzbezug und Einspeisung direkt vom Stromzähler,
  ohne Zwischenzähler. Zusammen mit einer PV-Anlage ergibt das Eigenverbrauch
  und Autarkiegrad.
- **Überschuss nutzen:** Wallbox, Heizstab oder Spülmaschine einschalten,
  wenn gerade ins Netz eingespeist wird.
- **Grundlast finden:** Die Wirkleistung in der Nacht zeigt, was dauerhaft
  läuft, die Werte je Phase zeigen, auf welcher Phase.
- **Verbrauch je Monat oder Abrechnungszeitraum:** Strom und Wärme, z. B. für
  die Nebenkostenabrechnung.
- **Wärme beobachten:** Wärmeleistung, Vor- und Rücklauftemperatur und
  Durchfluss zeigen, wann und wie viel Wärme abgenommen wird.
- **Ausfall bemerken:** eine Nachricht, wenn der Lesekopf keine Werte mehr
  liefert, etwa weil er vom Zähler abgefallen ist.

## Unterstützte Geräte

| Artikel | Gerät | Zähler |
|---|---|---|
| 800010 | WiFi IR SMI V32 | Stromzähler mit SML-Schnittstelle (moderne Messeinrichtung), hält mit Magnet |
| 800011 | WiFi IR SMI V32 SMA | wie 800010, mit externer Antenne |
| 800012 | WiFi IR WMZ V32 | Wärmezähler mit optischer Schnittstelle (M-Bus), hält mit Klebering |
| 800013 | WiFi IR WMZ V32 SMA | wie 800012, mit externer Antenne |
| 800006 | TTL IR SMI | Zusatzmodul für einen zweiten Stromzähler |
| 800014 | TTL IR WMZ | Zusatzmodul für einen zweiten Wärmezähler |

In Home Assistant heißen die Modelle „CTS WiFi IR SMI V32“ und „CTS WiFi IR
WMZ V32“, so wie der Lesekopf sie meldet. Die Ausführungen mit externer
Antenne melden dasselbe Modell.

**Stromzähler:** Der Lesekopf erkennt Geschwindigkeit und Signallage der
SML-Schnittstelle selbst und liest alle Werte, die der Zähler ausgibt, ohne
Zählerprofil oder Skript.

**Wärmezähler:** über M-Bus an der optischen Schnittstelle, die Firmware
beherrscht auch IEC 62056-21. Nicht jeder Wärmezähler wird unterstützt,
verschlüsselte Daten kann der Lesekopf nicht lesen. Bisher ist die
Integration an Zählern von Itron (ITR) erprobt.

**Zusatzmodul:** Es wird mit dem Verbindungskabel in die Buchse neben dem
USB-C-Anschluss gesteckt und in der Web-Oberfläche unter *Einstellungen →
Zusatzmodul (2. Zähler)* eingeschaltet. Der zweite Zähler erscheint in Home
Assistant als eigenes Gerät.

**Nicht unterstützt:**

- Leseköpfe mit **Tasmota-Firmware**, darunter die bisherige Ausführung des
  WiFi IR SMI V32 (Artikel 800004 und 800005). Sie bindest du wie bisher über
  MQTT ein.
- Leseköpfe mit HausMeter-Firmware **vor 0.8.0**. Sie lassen sich nicht
  einrichten, Home Assistant meldet dann „Firmware zu alt“.
- Leseköpfe anderer Hersteller.

## Voraussetzungen

1. Der Lesekopf ist eingerichtet, wie in seiner Kurzanleitung beschrieben:
   mit der App HausMeter oder über seinen eigenen WLAN-Zugang und die
   Einrichtungsseite. Er ist dann in deinem WLAN (nur 2,4 GHz) und hat ein
   Geräte-Passwort.
2. Die Firmware ist **0.8.0 oder neuer**. Die Version steht in der
   Web-Oberfläche des Lesekopfs unter *Firmware*, dort lässt sie sich auch
   aktualisieren. Der Lesekopf sucht täglich nach Updates; automatisch
   installiert werden sie nur, wenn du das einschaltest.
3. Home Assistant und Lesekopf sind im selben Netz. Für die Entdeckung muss
   mDNS durchkommen. Wenn nicht, trägst du die IP-Adresse von Hand ein.
4. Home Assistant **2026.10** oder neuer.

## Installation

Einmalig über den Home-Assistant-Marketplace: *Einstellungen → Marketplace*,
„HausMeter“ suchen, **Installieren**, danach Home Assistant neu starten.
Solange HausMeter noch nicht im Katalog steht, bindet dieser Knopf das
Repository in deinen Marketplace ein:

[![HausMeter im Marketplace öffnen](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Christians-Shop&repository=ha-hausmeter&category=integration)

<details>
<summary>Ohne Marketplace installieren</summary>

Den Ordner `custom_components/hausmeter` aus dem
[neuesten Release](https://github.com/Christians-Shop/ha-hausmeter/releases)
nach `config/custom_components/hausmeter` kopieren und Home Assistant neu
starten. Updates musst du dann selbst einspielen.

</details>

Nach der Installation findet Home Assistant jeden HausMeter-Lesekopf im Netz
von selbst.

## Einrichtung

1. Unter *Einstellungen → Geräte & Dienste* erscheint **„Entdeckt: HausMeter
   …“**. Auf **Hinzufügen** klicken.
2. Das **Geräte-Passwort** eingeben.
3. Hat das Gerät schon einen Lese-Schlüssel, fragt Home Assistant, ob er
   ersetzt werden soll (siehe unten).
4. Gerät benennen und einem Bereich zuordnen. Die Sensoren erscheinen sofort.

Wird das Gerät nicht entdeckt: *Einstellungen → Geräte & Dienste →
Integration hinzufügen → HausMeter* und die Adresse eintragen. Oder direkt:

[![HausMeter hinzufügen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=hausmeter)

### Eingaben

- **Adresse:** IP-Adresse oder Hostname des Lesekopfs, z. B. `192.168.1.50`.
  Wird nur bei der Einrichtung von Hand abgefragt, entdeckte Geräte bringen
  ihre Adresse mit. Du findest sie in der Web-Oberfläche des Lesekopfs oder
  in der Geräteliste deines Routers.
- **Geräte-Passwort:** das Passwort, mit dem du dich an der Web-Oberfläche des
  Lesekopfs anmeldest. Es wird **nicht gespeichert**.

### Was beim Verbinden passiert

Home Assistant meldet sich einmal mit dem Geräte-Passwort an und legt einen
zufälligen **Lese-Schlüssel** an. Gespeichert wird nur dieser Schlüssel. Er
erlaubt nur das Lesen von Zählerständen und aktuellen Werten, nicht das Ändern
von Einstellungen. Danach meldet sich Home Assistant wieder ab.

Ein Gerät hat genau **einen** Lese-Schlüssel. Ist schon einer eingerichtet,
etwa für ein eigenes Skript, fragt Home Assistant vor dem Ersetzen nach:
**Ersetzen und fortfahren** oder **Abbrechen, Schlüssel behalten**. Ein
ersetzter Schlüssel gilt sofort nicht mehr.

### Adresse ändern

Bekommt der Lesekopf eine neue IP-Adresse, zieht die Entdeckung sie meist
selbst nach. Von Hand: *Geräte & Dienste → HausMeter → ⋮ → Neu konfigurieren*.
Home Assistant prüft dabei, dass unter der neuen Adresse dasselbe Gerät
antwortet.

## Funktionen

Welche Sensoren es gibt, bestimmt der Zähler. Die Integration legt an, was
der Lesekopf in seinem Katalog meldet, auch wenn ein Wert erst später
dazukommt. Zählerstände liefert das Gerät in Wh, Home Assistant zeigt sie in
kWh an.

### Sensoren für Strom

- **Bezug gesamt**, **Bezug Tarif 1**, **Bezug Tarif 2**
  - Zählerstand des Netzbezugs in kWh, fürs Energie-Dashboard geeignet.
  - Tarife nur bei Zählern, die sie melden.
- **Einspeisung gesamt**, **Einspeisung Tarif 1**, **Einspeisung Tarif 2**
  - Zählerstand der Einspeisung in kWh. Nur bei Zweirichtungszählern.
- **Wirkleistung**, **Wirkleistung L1/L2/L3**
  - Aktuelle Leistung in W, gesamt und je Phase. Bei den meisten Zählern ist
    sie bei Einspeisung negativ.
- **Spannung L1/L2/L3** (V), **Strom L1/L2/L3** (A), **Netzfrequenz** (Hz),
  **Leistungsfaktor**
  - Nur bei Zählern, die diese Werte freigeben. Viele Zähler zeigen sie erst
    nach Eingabe der PIN des Netzbetreibers.
- **Blindenergie Bezug/Einspeisung**, **Blindleistung L1/L2/L3**,
  **Phasenwinkel**
  - Standardmäßig deaktiviert.

> [!TIP]
> Fürs Energie-Dashboard nimmst du **Bezug gesamt** als Netzbezug und
> **Einspeisung gesamt** als Netzeinspeisung, bei Zweitarifzählern die
> Tarifwerte einzeln.

### Sensoren für Wärme

- **Wärmemenge**: Zählerstand in kWh, fürs Energie-Dashboard geeignet.
- **Wärmeleistung**: aktuelle Leistung in W.
- **Volumen**: Zählerstand in m³.
- **Durchfluss**: in m³/h.
- **Vorlauftemperatur**, **Rücklauftemperatur**: in °C.
- **Temperaturdifferenz**: in K.

### Textangaben (Diagnose)

Angaben wie Geräte-ID, Hersteller, Medium, Zustand oder Zählerzeit erscheinen
unter **Diagnose**, mit dem Namen, den der Lesekopf meldet.

Werte, die die Integration keiner bekannten Größe zuordnen kann, erscheinen mit
ihrer Einheit, sind aber standardmäßig deaktiviert.

> [!IMPORTANT]
> Deaktivierte Sensoren schaltest du unter *Gerät → Entitäten → Sensor →
> Einstellungen → Aktiviert* ein.

### Zweiter Zähler am Zusatzmodul

Ein zweiter Zähler erscheint als eigenes Gerät, verknüpft mit dem Lesekopf.
Wird das Zusatzmodul dauerhaft entfernt, lässt sich das Gerät unter
*Gerät → ⋮ → Löschen* entfernen. Das geht erst, wenn der Lesekopf den Kanal
nicht mehr meldet. Von selbst löscht die Integration nichts: Nach einem
Neustart des Lesekopfs fehlen die Kanäle kurz, bis die ersten Telegramme
ankommen.

### Aktionen

Die Integration stellt keine eigenen Aktionen bereit.

## Beispiele

Die Entitäts-IDs sind Beispiele für einen Lesekopf namens „HausMeter Strom“.
Die echten stehen unter *Geräte & Dienste → HausMeter → Gerät*.

### Verbrauch je Monat

*Einstellungen → Geräte & Dienste → Helfer → Helfer erstellen →
Verbrauchszähler*: Eingangssensor **Bezug gesamt** oder **Wärmemenge**, Zyklus
**Monatlich**. Der Helfer zählt ab Monatsanfang und setzt sich selbst zurück.

### Heizstab bei Überschuss einschalten

Wird 10 Minuten lang mehr als 2 kW eingespeist, geht der Heizstab an. Prüfe
vorher am Verlauf der Wirkleistung an einem sonnigen Mittag, ob dein Zähler
Einspeisung negativ meldet.

```yaml
alias: Heizstab bei Überschuss einschalten
triggers:
  - trigger: numeric_state
    entity_id: sensor.hausmeter_strom_wirkleistung
    below: -2000
    for:
      minutes: 10
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.heizstab
mode: single
```

Ein zweiter Ablauf mit `above: -200` schaltet wieder aus. Der Abstand zwischen
den Schwellen verhindert ständiges Schalten bei wechselnder Bewölkung.

### Nachricht, wenn der Lesekopf keine Werte liefert

```yaml
alias: HausMeter liefert keine Werte
triggers:
  - trigger: state
    entity_id: sensor.hausmeter_strom_bezug_gesamt
    to: unavailable
    for:
      minutes: 30
actions:
  - action: notify.send_message
    target:
      entity_id: notify.mein_handy
    data:
      title: HausMeter
      message: >-
        Der Lesekopf liefert seit 30 Minuten keine Werte. Sitzt er noch auf
        dem Zähler?
mode: single
```

Beim Wärmezähler die Frist an den Abfragetakt des Lesekopfs anpassen. Bei
stündlicher Auslesung sind kurze Lücken normal.

## Aktualisierung der Daten

Home Assistant fragt den Lesekopf im Heimnetz ab (lokale Abfrage):

- **Stromzähler:** alle **10 Sekunden** die aktuellen Werte.
- **Wärmezähler:** alle **60 Sekunden**. Den Zähler selbst liest der Lesekopf
  in dem Takt aus, der in seiner Web-Oberfläche unter *Auslesung* eingestellt
  ist: von alle 15 Minuten bis täglich, ab Werk alle 12 Stunden. Jede
  Auslesung kostet Batterie im Zähler, ein kurzer Takt ist deshalb nicht
  immer sinnvoll.
- **Katalog der Werte:** alle 5 Minuten. So erscheinen neue Werte, etwa nach
  Anschluss eines Zusatzmoduls, ohne Neueinrichtung.

Liegt kein aktueller Wert vor, weil der Lesekopf abgefallen oder eine
Wärmezähler-Auslesung überfällig ist, werden die Sensoren **nicht
verfügbar**. Alte Zahlen werden nie als aktuell angezeigt.

## Bekannte Grenzen

- Die Integration ändert keine Einstellungen am Lesekopf, außer dem
  Lese-Schlüssel, und löst keine Wärmezähler-Auslesung aus.
- Kein MQTT. Wer MQTT nutzen will, stellt es in der Web-Oberfläche des
  Lesekopfs ein. Beides lässt sich parallel nutzen.
- Ist die Auslesung des Wärmezählers auf „Aus – nur auf Knopfdruck“
  gestellt, werden seine Sensoren 15 Minuten nach einer Auslesung nicht
  verfügbar.
- Der Lesekopf hält die Zählerwerte nur im Arbeitsspeicher. Nach einem
  Stromausfall sind die Sensoren nicht verfügbar, bis der Zähler wieder
  gelesen wurde (Strom: Sekunden, Wärme: nächste Auslesung).
- Ein Gerät hat nur einen Lese-Schlüssel. Ein zweites Home Assistant oder ein
  eigenes Skript müssen sich diesen Schlüssel teilen.
- Welche Werte ein Stromzähler liefert, legt der Zähler fest, nicht die
  Integration (siehe PIN des Netzbetreibers).

## Fehlersuche

<details>
<summary><b>Das Gerät wird nicht entdeckt</b></summary>

Home Assistant findet den Lesekopf über mDNS (Zeroconf).

1. Sind Lesekopf und Home Assistant im selben Netz und Subnetz?
2. Läuft Home Assistant im Docker-Container, braucht er `network_mode: host`.
3. Gäste-WLAN, VLANs oder eine „Client-Isolierung“ im Router blockieren mDNS.
4. Ist die Firmware 0.8.0 oder neuer? Ältere Firmware lässt sich nicht
   einrichten.

Klappt es nicht, richtest du das Gerät mit seiner IP-Adresse von Hand ein.

</details>

<details>
<summary><b>„Das Gerät ist nicht erreichbar“</b></summary>

Die Adresse ist falsch, oder der Lesekopf ist gerade nicht im WLAN. Rufe die
Adresse im Browser auf: Erscheint die Web-Oberfläche, stimmt sie. Damit sich
die Adresse nicht ändert, kannst du im Router eine feste IP für den Lesekopf
vergeben.

</details>

<details>
<summary><b>„Das Passwort ist falsch“ oder „Zu viele Fehlversuche“</b></summary>

Gemeint ist das Passwort der Web-Oberfläche des Lesekopfs, nicht das deines
Home Assistant. Nach 5 falschen Versuchen nimmt der Lesekopf eine Minute lang
keine Anmeldung an. Danach erneut versuchen.

</details>

<details>
<summary><b>„Gerät erst einrichten“</b></summary>

Der Lesekopf ist im Auslieferungszustand oder wurde zurückgesetzt und hat
kein Geräte-Passwort. Richte ihn zuerst ein, wie in seiner Kurzanleitung
beschrieben, danach erneut hinzufügen.

</details>

<details>
<summary><b>„Firmware zu alt“ oder Reparaturhinweis „Firmware aktualisieren“</b></summary>

Die Firmware ist älter als 0.8.0. Aktualisiere sie über die Web-Oberfläche des
Lesekopfs. Bei einem schon eingerichteten Gerät kommen die Werte weiter an, der
Hinweis verschwindet nach dem Update von selbst.

</details>

<details>
<summary><b>Reparaturhinweis „Integration aktualisieren“</b></summary>

Die Firmware spricht eine neuere Version der Schnittstelle, als diese
Integration kennt. Aktualisiere HausMeter im Marketplace und starte Home
Assistant neu.

</details>

<details>
<summary><b>„Erneut authentifizieren“</b></summary>

Der Lese-Schlüssel wurde in der Web-Oberfläche des Lesekopfs geändert oder
gelöscht, oder ein anderes System hat ihn ersetzt. Klicke auf **Erneut
authentifizieren** und gib das Geräte-Passwort ein.

</details>

<details>
<summary><b>Sensoren sind nicht verfügbar</b></summary>

Der Lesekopf erreicht Home Assistant, empfängt aber keine Daten vom Zähler.
Schalte in der Web-Oberfläche des Lesekopfs unter *Einstellungen* die
**Expertenansicht** ein und sieh unter *Diagnose* nach, ob Telegramme
ankommen. Häufige Ursachen: Der Lesekopf sitzt schief auf der optischen
Schnittstelle, beim Wärmezähler ist die Optik verschmutzt (Reinigungstuch
liegt bei), oder beim Stromzähler ist die erweiterte Datenausgabe (PIN des
Netzbetreibers) aus. Beim Wärmezähler kommen Werte erst nach der nächsten
Auslesung; mit **Jetzt auslesen** in der Web-Oberfläche löst du eine sofort
aus.

</details>

Ausführliche Anleitungen zum Lesekopf selbst stehen im
[Wiki von Christians Technikshop](https://wiki.christians-shop.de), Fragen zum
Gerät beantwortet der Support unter info@christians-shop.de.

### Fehler melden

Lege ein [Issue](https://github.com/Christians-Shop/ha-hausmeter/issues)
an und hänge die **Diagnosedaten** an: *Geräte & Dienste → HausMeter → ⋮ →
Diagnose herunterladen*. Sie enthalten keinen Lese-Schlüssel. Hilfreich ist
außerdem das Debug-Protokoll: *HausMeter → ⋮ → Debug-Protokollierung
aktivieren*, Fehler auslösen, wieder ausschalten, die Datei wird dann
heruntergeladen.

## Entfernen

Die Integration wird wie jede andere entfernt:

1. *Einstellungen → Geräte & Dienste → HausMeter → ⋮ → Löschen*.
2. Im Marketplace HausMeter deinstallieren, wenn du keinen Lesekopf mehr
   nutzt.
3. Der Lese-Schlüssel bleibt auf dem Gerät gespeichert. Du kannst ihn in der
   Web-Oberfläche des Lesekopfs löschen: *Einstellungen*, Expertenansicht
   einschalten, Karte *Lese-Schlüssel*.

## Mitmachen

Fehlerberichte, Ideen und Pull Requests sind willkommen, siehe
[CONTRIBUTING.md](CONTRIBUTING.md). Sicherheitslücken bitte nicht als Issue
melden, sondern wie in [SECURITY.md](SECURITY.md) beschrieben.

## Lizenz

Apache-2.0, siehe [LICENSE](LICENSE).
