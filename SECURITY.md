# Sicherheit

## Lücke melden

Bitte melde Sicherheitslücken **nicht** als öffentliches Issue, sondern
vertraulich über
[„Report a vulnerability“](https://github.com/Christians-Shop/ha-hausmeter/security/advisories/new)
in diesem Repository. Beschreibe, was betroffen ist und wie es sich nachstellen
lässt. Du bekommst innerhalb von sieben Tagen eine Rückmeldung.
Alternativ per E-Mail an security@christians-shop.de.

Betrifft die Lücke die Firmware des Lesekopfs und nicht diese Integration,
melde sie trotzdem hier; wir geben sie weiter.

## Unterstützte Versionen

Sicherheitskorrekturen gibt es für die jeweils neueste Version.

## Was die Integration speichert

Home Assistant speichert je Gerät nur den Lese-Schlüssel, nie das
Geräte-Passwort. Der Lese-Schlüssel erlaubt nur das Lesen von Werten. Die
Kommunikation läuft im Heimnetz über HTTP; der Schlüssel wird im Header
`Authorization` übertragen, nie in der Adresse.
