# Mitmachen

Danke für dein Interesse an HausMeter. Fehlerberichte, Ideen und Pull Requests
sind willkommen.

## Fehler und Ideen

Nutze die Vorlagen unter
[Issues](https://github.com/ChristiansTech-blog/ha-hausmeter/issues/new/choose).
Bei Fehlern helfen die Diagnosedaten und das Debug-Protokoll (siehe README,
„Fehler melden“).

## Entwicklungsumgebung

Python 3.14 und [uv](https://docs.astral.sh/uv/):

```bash
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt
```

Vor jedem Pull Request:

```bash
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pytest -q --cov=custom_components.hausmeter --cov-report=term-missing
```

hassfest lokal:

```bash
docker run --rm -v "$PWD":/github/workspace ghcr.io/home-assistant/hassfest
```

## Tests

Die Tests laufen gegen eine Gerätesimulation (`tests/simulator.py`), einen
echten HTTP-Server auf 127.0.0.1, der die lokale Schnittstelle des Lesekopfs
nachbildet. Die Abdeckung soll über 95 % bleiben.

`scripts/record_device.py` spielt die Einrichtung gegen einen echten Lesekopf
durch und schreibt die Antworten anonymisiert mit. Echte Seriennummern und
Zählernummern gehören nicht ins Repository.

## Regeln für Änderungen

- Texte für Nutzer auf Deutsch in du-Anrede, Bezeichner im Code auf Englisch.
- Übersetzungen in `translations/de.json` und `en.json` pflegen, beide mit
  denselben Schlüsseln.
- Die Kennungen von Geräten (`<Gerätetyp>_<Seriennummer>`) und Entitäten
  (`<Geräte-Kennung>_<Datenpunkt>`) nie ändern: Das bricht Verlauf und
  Energie-Dashboard.
- Die Kommunikation mit dem Gerät gehört in `api.py` und hängt nicht an Home
  Assistant.
- Ein Pull Request je Thema, klein halten.

## Verhalten

Wir gehen freundlich und respektvoll miteinander um, nach dem
[Contributor Covenant](https://www.contributor-covenant.org/de/version/2/1/code_of_conduct/).
Verstöße bitte vertraulich an den Verantwortlichen melden (siehe SECURITY.md).

Mit einem Beitrag stimmst du zu, dass er unter der Lizenz des Projekts
(Apache-2.0) steht.
