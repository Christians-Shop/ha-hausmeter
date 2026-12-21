"""icons.json passt zu den Übersetzungen."""

from __future__ import annotations

import json
from pathlib import Path

COMPONENT = Path(__file__).parent.parent / "custom_components" / "hausmeter"


def test_icons_match_translation_keys() -> None:
    """Jedes Icon gehört zu einem echten Übersetzungsschlüssel und ist ein MDI-Icon."""
    icons = json.loads((COMPONENT / "icons.json").read_text("utf-8"))
    for lang in ("de", "en"):
        sensors = json.loads(
            (COMPONENT / "translations" / f"{lang}.json").read_text("utf-8")
        )["entity"]["sensor"]
        assert set(icons["entity"]["sensor"]) <= set(sensors), lang
    for spec in icons["entity"]["sensor"].values():
        assert spec["default"].startswith("mdi:")
