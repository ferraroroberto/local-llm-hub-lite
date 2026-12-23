"""Structural check for the recurring documentation-audit bucket (issue #55).

The README's "### Models" paragraph drifted from the shipped SPA twice in a
row: it listed a per-row ``engine`` field the row never renders, and promised
a log tail the SPA did not show. Both claims are checked against their ground
truth in ``models.js`` instead of being hand-verified per audit pass.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
MODELS_JS = (ROOT / "app_web" / "static" / "models" / "models.js").read_text(encoding="utf-8")


def _models_tab_section() -> str:
    match = re.search(r"### Models\n\n(.+?)\n\n### Playground", README, re.S)
    assert match, "README's '### Models' section moved or was removed — update this check's anchor"
    return match.group(1)


def test_models_tab_log_claim_matches_the_spa():
    """The README names the model log exactly when models.js reads it."""
    reads_the_log = "/log?limit=" in MODELS_JS
    names_the_log = "model log" in _models_tab_section().lower()
    assert reads_the_log == names_the_log, (
        "README's Models-tab paragraph and models.js disagree on whether the "
        "SPA shows a model's log tail (app_web/static/models/models.js)"
    )


def test_models_tab_field_list_matches_rendered_meta_fields():
    """The per-card field list README quotes must name a field models.js's
    meta line actually renders (``backend``), not the unrendered registry
    field (``engine``) that caused the prior drift."""
    section = _models_tab_section()
    sentence = section.split(".", 1)[0]  # "One row per registry row: ..."
    assert "engine" not in sentence.lower(), (
        "README lists 'engine' as a per-card field, but models.js's meta "
        "line renders m.backend, never m.engine (app_web/static/models/models.js)"
    )
    assert "backend" in sentence.lower(), (
        "README's Models-tab field list should name the field models.js's "
        "meta line actually renders (m.backend)"
    )
