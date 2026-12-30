"""Fixed, invented machine readings for a hub whose screens are captured.

The design-review synthetic instance (``scripts.design_review_synthetic``) and
the e2e suite's hub in surface-capture mode call :func:`install` before the hub
boots, so no page shows this machine's health, load, drives, install state,
Copilot sessions or LAN address, and two captures of one commit match.
Only the sample time is real, so the readings never turn stale.

``python -m scripts.synthetic_readings <uvicorn arguments>`` installs them and
runs uvicorn in the same process.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src import install as install_checks  # noqa: E402
from src.health import lanes as lane_load  # noqa: E402
from src.health import watch as health_watch  # noqa: E402
from src.observability import system_stats  # noqa: E402
from src.process import server_process  # noqa: E402
from src.usage import copilot_usage  # noqa: E402

HOST_ID = "this-pc"


def _health_probes() -> Dict[str, Callable[[], Any]]:
    """One quiet machine, under the same probe names as the live readings."""
    tcp = {"percent": 2.0, "used": 320, "total": 16384, "range": [49152, 65535], "time_wait": 40}
    udp = {"percent": 0.1, "used": 16, "total": 16384, "range": [49152, 65535]}
    holder = {"name": "demo-app.exe", "pid": 4242, "value": 60, "tcp": 60, "udp": 0, "rate_per_hour": None}
    return {
        "memory": lambda: {"commit_gb": 24.0, "commit_limit_gb": 64.0, "commit_percent": 37.5,
                           "ram_available_gb": 20.0, "ram_available_percent": 62.5},
        "ports": lambda: {"tcp": dict(tcp), "udp": dict(udp), "top_holders": [dict(holder)]},
        "disk": lambda: [{"disk": "PhysicalDrive0", "drives": ["C:"], "busy_percent": 3.0, "queue": 0,
                          "read_ms": 1.0, "write_ms": 1.0}],
        "processes": lambda: [{"name": "demo-app.exe", "pid": 4242, "value": 800.0, "rate_per_hour": None}],
        "space": lambda: [{"drive": "C:", "free_gb": 500.0, "total_gb": 1000.0, "free_percent": 50.0}],
        "port_events": lambda: [],
    }


def _health_watch() -> health_watch.HealthWatch:
    watch = health_watch.HealthWatch(_health_probes(), host_id=lambda: HOST_ID)
    # Filled now, so the first page load already has the verdict the later ticks repeat.
    watch.tick()
    return watch


class _NoLanes(lane_load.LaneWatch):
    """No process of this machine: every tick keeps the first-sample state."""

    def tick(self) -> Dict[str, Any]:
        return self.current()


def _ram() -> Dict[str, float]:
    return {"used_gb": 12.0, "total_gb": 32.0, "percent": 37.5}


def _cpu() -> Dict[str, float]:
    return {"percent": 12.0}


def _gpus() -> List[Dict[str, Any]]:
    return [{"name": "NVIDIA GeForce RTX 4060", "used_mb": 2048.0, "total_mb": 8192.0,
             "vram_percent": 25.0, "util_percent": 8.0}]


def _report() -> install_checks.Report:
    return install_checks.Report(checks=[
        install_checks.Check("python", "Python", detail="3.12"),
        install_checks.Check("deps", "Python packages", detail="all installed"),
        install_checks.Check("gpu", "GPU", detail="NVIDIA GeForce RTX 4060, 8192 MB"),
        install_checks.Check("llama_cpp", "llama.cpp", detail="installed"),
        install_checks.Check("whisper_cpp", "whisper.cpp", detail="installed"),
    ])


def _run_all_checks(*, use_cache: bool = False) -> install_checks.Report:
    return _report()


def _cached_report(max_age_s: float) -> "tuple[install_checks.Report, float]":
    return _report(), 0.0


def _copilot_usage() -> Dict[str, Any]:
    def source(source_id: str, label: str) -> Dict[str, Any]:
        return {"id": source_id, "label": label, "state": "ok", "reason": None,
                "windows": {"7": {"sessions": 4, "requests": 24}, "30": {"sessions": 15, "requests": 90}},
                "unreadable_files": 0, "sessions_without_totals": 0}

    return {"read_at": time.time(),
            "sources": [source("cli", "Copilot CLI"), source("vscode", "VS Code chat")]}


def install(patch: Callable[[Any, str, Any], None] = setattr) -> None:
    """Swap every live machine reading for its invented one; ``patch`` is
    ``setattr`` or a test's ``monkeypatch.setattr``. Call before the hub boots."""
    patch(health_watch, "WATCH", _health_watch())
    patch(lane_load, "WATCH", _NoLanes())
    patch(system_stats, "ram_stats", _ram)
    patch(system_stats, "cpu_stats", _cpu)
    patch(system_stats, "gpu_stats", _gpus)
    patch(install_checks, "run_all_checks", _run_all_checks)
    patch(install_checks, "cached_report", _cached_report)
    patch(copilot_usage, "read_usage", _copilot_usage)
    patch(server_process, "lan_ip", lambda: None)


def main(argv: List[str]) -> None:
    from uvicorn.main import main as uvicorn_main

    install()
    uvicorn_main(argv)


if __name__ == "__main__":
    main(sys.argv[1:])
