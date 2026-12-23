"""Worker pool sizes: the defaults, their bounds, and the owner's saved overrides.

``config/worker_pools.json`` (gitignored, ``{"hot-poll": 8, ...}``) holds the
sizes the owner chose in Settings. :mod:`src.http.request_pools` reads it once at import,
because an executor's size is fixed when it is built, so a saved size applies
at the next hub restart. The one-thread ``sampler`` and ``health`` lanes are not
here: each is one loop on its own lane, so a second thread would do nothing.

A missing, unreadable or malformed file, or one entry that is out of range,
never stops the hub: the affected pool keeps its default and a warning names
why. Saving is stricter: :func:`validate` refuses a bad value with a message
the Settings sheet shows as-is.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from src.process.runtime_files import checked_write_path

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_PATH = PROJECT_ROOT / "config" / "worker_pools.json"

MIN_SIZE = 1
# A pool is an upper bound on threads for blocking work; past this the box is
# short of memory and ports long before the work gets faster.
MAX_SIZE = 64


@dataclass(frozen=True)
class PoolSpec:
    """One pool's id, its Settings label, what it runs, and its default size."""

    id: str
    label: str
    description: str
    default: int


SPECS: tuple[PoolSpec, ...] = (
    PoolSpec("hot-poll", "Hot poll", "Status reads a page polls and the readiness probes behind the Models tab.", 8),
    PoolSpec("heavy-read", "Heavy read", "Install checks and log reads: rare and slow.", 2),
    PoolSpec("user-action", "User action", "A click that runs a fix or saves a setting.", 4),
    PoolSpec("backend-lifecycle", "Backend lifecycle", "Starting and stopping models, and unloading idle ones.", 4),
    PoolSpec("backend-ready", "Backend ready", "Requests waiting for an on-demand model to finish loading, one thread each.", 8),
)

DEFAULTS: Dict[str, int] = {spec.id: spec.default for spec in SPECS}


def validate(sizes: Mapping[str, Any]) -> Dict[str, int]:
    """The sizes as ints, or ``ValueError`` naming the first pool that is not a whole number in range."""
    clean: Dict[str, int] = {}
    for pool_id, value in sizes.items():
        if pool_id not in DEFAULTS:
            raise ValueError(f"unknown pool {pool_id!r}; the pools are {', '.join(DEFAULTS)}")
        # bool is an int subclass: ``true`` is not a size.
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{pool_id}: size must be a whole number from {MIN_SIZE} to {MAX_SIZE}, got {value!r}")
        if not MIN_SIZE <= value <= MAX_SIZE:
            raise ValueError(f"{pool_id}: size must be from {MIN_SIZE} to {MAX_SIZE}, got {value}")
        clean[pool_id] = value
    return clean


def load_saved(path: Optional[Path] = None) -> Dict[str, int]:
    """The owner's saved sizes, minus anything unusable (each such entry logs and falls back to its default)."""
    try:
        data = json.loads((path or DEFAULT_PATH).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.warning("⚠️ worker pool sizes: cannot read the saved file (%s); using defaults", exc)
        return {}
    if not isinstance(data, dict):
        logger.warning("⚠️ worker pool sizes: top level is %s, not an object; using defaults", type(data).__name__)
        return {}
    saved: Dict[str, int] = {}
    for pool_id, value in data.items():
        try:
            saved.update(validate({pool_id: value}))
        except ValueError as exc:
            logger.warning("⚠️ worker pool sizes: %s; using the default", exc)
    return saved


def effective_sizes(path: Optional[Path] = None) -> Dict[str, int]:
    """Every pool's size: the saved one, else the default."""
    return {**DEFAULTS, **load_saved(path)}


def save(sizes: Mapping[str, Any], path: Optional[Path] = None) -> Dict[str, int]:
    """Validate ``sizes``, merge them over the saved ones, write the file; returns what is saved."""
    clean = validate(sizes)
    merged = {**load_saved(path), **clean}
    target = checked_write_path(path or DEFAULT_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    logger.info("💾 Saved worker pool sizes %s; they apply at the next hub restart", merged)
    return merged
