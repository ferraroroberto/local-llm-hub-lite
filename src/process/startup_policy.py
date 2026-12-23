"""Which models come up with the hub: each launchable model's ``startup`` policy.

The Settings › Startup group reads and saves it. ``eager`` models are started
by the hub at boot (``model_registry.desired_model_ids``); ``on_demand`` ones
wait for their first request. A change is saved to this PC's gitignored
overlay, ``config/models.local.yaml``, under ``models.<id>.startup``, so the
tracked registry is never edited and a pull never conflicts with it. It takes
effect the next time the hub starts: saving starts and stops nothing.

The overlay is re-written as YAML, so a comment inside it is lost on save;
the comment block at its top is kept.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

import yaml

from src import host_profile
from src.process import model_registry
from src.process.model_registry import STARTUP_EAGER, STARTUP_ON_DEMAND
from src.process.runtime_files import checked_write_path

logger = logging.getLogger(__name__)


class UnknownModel(ValueError):
    """The id names no launchable model on this machine."""


def startup_rows() -> List[Dict[str, Any]]:
    """One row per model this machine launches: its id, the name clients send, and
    whether it comes up with the hub."""
    return [
        {"id": m.id, "name": m.display_name or m.id, "engine": m.engine,
         "with_hub": m.startup == STARTUP_EAGER}
        for m in model_registry.enabled_models() if model_registry.is_launchable(m)
    ]


def _header(text: str) -> str:
    """The comment block at the top of the overlay, kept across a save."""
    lines = []
    for line in text.splitlines():
        if not line.startswith("#"):
            break
        lines.append(line)
    return "\n".join(lines) + "\n" if lines else ""


def set_with_hub(model_id: str, with_hub: bool) -> List[Dict[str, Any]]:
    """Save whether ``model_id`` starts with the hub and return the fresh rows."""
    if model_id not in {row["id"] for row in startup_rows()}:
        raise UnknownModel(f"no launchable model {model_id!r} on this machine")
    path = host_profile.local_overlay_path()
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    overlay = yaml.safe_load(text) if text else {}
    if not isinstance(overlay, dict):
        raise ValueError(f"{path.name} must be a YAML mapping")
    models = overlay.setdefault("models", {})
    if not isinstance(models, dict):
        raise ValueError(f"{path.name}: 'models' must be a mapping")
    row = models.setdefault(model_id, {})
    if not isinstance(row, dict):
        raise ValueError(f"{path.name}: 'models.{model_id}' must be a mapping")
    row["startup"] = STARTUP_EAGER if with_hub else STARTUP_ON_DEMAND
    body = _header(text) + yaml.safe_dump(overlay, sort_keys=False, allow_unicode=True)
    # runtime-write-exempt: config/models.local.yaml is the owner's machine-local config, written on their toggle
    checked_write_path(path).write_text(body, encoding="utf-8")
    host_profile.clear_config_cache()
    logger.info("ℹ️ startup: %s now %s with the hub (saved to %s)", model_id,
                "starts" if with_hub else "no longer starts", path.name)
    return startup_rows()
