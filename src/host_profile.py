"""Resolve the host profile from config/models.yaml.

The ``hosts:`` block holds exactly one row (this fork serves a single
machine): its ``enabled:`` list names the registry rows the hub serves and
its optional ``vram_mb`` is the on-demand overcommit ceiling.

``_load_config()`` below is also the single cached YAML loader for
``config/models.yaml`` — ``src/process/model_registry.py`` imports it directly
rather than keeping its own parallel cache of the same file, and the
admin roles router reads the raw ``roles:`` block through it. A
machine-local ``config/models.local.yaml`` beside it is deep-merged on top.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config" / "models.yaml"
# Machine-local overlay beside ``CONFIG_PATH`` (gitignored): this PC's own
# choices (enabled list, role targets, a row's startup) without editing the
# tracked registry, so a pull never conflicts with them.
LOCAL_OVERLAY_NAME = "models.local.yaml"


def local_overlay_path() -> Path:
    """The overlay that sits beside the active ``CONFIG_PATH``."""
    return CONFIG_PATH.with_name(LOCAL_OVERLAY_NAME)


def merge_overlay(base: Dict[str, Any], overlay: Dict[str, Any]) -> Dict[str, Any]:
    """Deep-merge ``overlay`` into a copy of ``base``: mappings merge, anything else replaces."""
    out = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge_overlay(out[key], value)
        else:
            out[key] = value
    return out


@dataclass(frozen=True)
class HostProfile:
    id: str
    enabled: List[str]
    # Discrete-GPU VRAM ceiling in MB. The on-demand lifecycle sums
    # the running models' ``est_vram_mb`` and warns (advisory only, never
    # blocks) when a load would exceed this. Unset disables the warning.
    vram_mb: Optional[int] = None


# Parsed-YAML cache, keyed by the resolved config path. The README's
# contract is "edit the YAML and restart the hub to pick up changes," so a
# single hub request shouldn't pay several YAML parses behind the scenes
# (resolve() + hub_port() + hub_bind_host() + model_registry's all_models()/
# desired_model_ids() all read the same file). Keying on the path means
# swapping ``CONFIG_PATH`` (as the tests do) transparently busts the cache.
_CONFIG_CACHE: Dict[str, Dict[str, Any]] = {}


def _load_config() -> Dict[str, Any]:
    key = str(CONFIG_PATH)
    cached = _CONFIG_CACHE.get(key)
    if cached is not None:
        return cached
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"config file missing: {CONFIG_PATH}")
    data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    overlay_path = local_overlay_path()
    if overlay_path.is_file():
        overlay = yaml.safe_load(overlay_path.read_text(encoding="utf-8")) or {}
        if not isinstance(overlay, dict):
            raise ValueError(f"{overlay_path} must be a YAML mapping")
        data = merge_overlay(data, overlay)
    _CONFIG_CACHE[key] = data
    return data


def clear_config_cache() -> None:
    """Forget the parsed config, so the next read sees a file just saved."""
    _CONFIG_CACHE.clear()


def resolve() -> HostProfile:
    """Return the profile for the sole ``hosts:`` row."""
    hosts: Dict[str, Any] = _load_config().get("hosts") or {}
    if not hosts:
        raise RuntimeError(f"no 'hosts' defined in {CONFIG_PATH}")
    host_id, row = next(iter(hosts.items()))
    return HostProfile(
        id=host_id,
        enabled=list(row.get("enabled", []) or []),
        vram_mb=int(row["vram_mb"]) if row.get("vram_mb") is not None else None,
    )


# Beside the full hub's :8000 on one machine, so the lite hub defaults to its own port.
DEFAULT_HUB_PORT = 8020


def hub_port() -> int:
    cfg = _load_config()
    return int((cfg.get("hub") or {}).get("port", DEFAULT_HUB_PORT))


def hub_bind_host() -> str:
    cfg = _load_config()
    # security-exempt: deliberate LAN bind; apart from the health, info, docs, sign-in and static-page
    # paths, a remote caller needs the bearer token or an allowlisted address, even with no token set
    return str((cfg.get("hub") or {}).get("bind_host", "0.0.0.0"))


# A count above this is a typo, not a CPU: refuse it rather than oversubscribe a worker.
MAX_FOUNDRY_CPU_THREADS = 64


def foundry_cpu_threads() -> Optional[int]:
    """Native CPU threads for a Foundry worker; ``None`` leaves its environment as inherited."""
    value = (_load_config().get("foundry") or {}).get("cpu_threads")
    if value is None:
        return None
    # ``bool`` is an ``int`` subclass: ``cpu_threads: true`` must not mean one thread.
    if type(value) is not int or not 1 <= value <= MAX_FOUNDRY_CPU_THREADS:
        raise ValueError(
            f"`foundry.cpu_threads` must be a whole number from 1 to {MAX_FOUNDRY_CPU_THREADS}, got {value!r}"
        )
    return value


@dataclass(frozen=True)
class LaneLoadLimits:
    """When a lane counts as heavy: above ``heavy_percent`` of the machine's CPU
    for ``heavy_sustain_s`` without a break."""

    heavy_percent: float = 25.0
    # Long enough that a short compile or test collection does not flag its lane.
    heavy_sustain_s: float = 30.0


def lane_load_limits() -> LaneLoadLimits:
    """The optional ``lane_load:`` block; a missing key keeps its default."""
    block = _load_config().get("lane_load") or {}
    defaults = LaneLoadLimits()
    values: Dict[str, float] = {}
    for key, ceiling in (("heavy_percent", 100.0), ("heavy_sustain_s", 3600.0)):
        value = block.get(key, getattr(defaults, key))
        # ``bool`` is an ``int`` subclass: ``heavy_percent: true`` must not mean 1%.
        if type(value) not in (int, float) or not 0 < value <= ceiling:
            raise ValueError(f"`lane_load.{key}` must be a number above 0 and up to {ceiling:g}, got {value!r}")
        values[key] = float(value)
    return LaneLoadLimits(**values)


# app-launcher-lite on the same machine.
DEFAULT_LAUNCHER_URL = "https://127.0.0.1:8465"  # port-host-exempt: the default behind lane_load.launcher_url


def launcher_url() -> str:
    """Where the lane load asks for the launcher's running Jobs
    (``lane_load.launcher_url``); empty means this machine has no launcher."""
    value = (_load_config().get("lane_load") or {}).get("launcher_url", DEFAULT_LAUNCHER_URL)
    if not isinstance(value, str):
        raise ValueError(f"`lane_load.launcher_url` must be text, got {value!r}")
    return value.strip().rstrip("/")


if __name__ == "__main__":
    # The .bat launchers ask for the port here, so no script repeats the number.
    sys.stdout.write(f"{hub_port()}\n")
