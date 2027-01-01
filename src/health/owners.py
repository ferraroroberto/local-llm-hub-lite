"""The whole machine's CPU split by who spent it, in local-llm-hub's owner kinds.

``lane``, ``job``, ``app``, ``other``, ``unknown``, ``unseen`` and ``idle``
together are every core for the whole window. ``unseen`` is what the machine
used beyond the processes that were read: ones that started and ended between
two samples. An owner with a process that could not be read is unknown, never
zero.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import psutil

from .jobs import RunningJobs
from .process_table import ProcessFacts, ProcessRow

LANE, JOB, APP, OTHER, UNKNOWN = "lane", "job", "app", "other", "unknown"
# The launcher stamps a Job's recorded start time just after the process is created.
_SAME_START_S = 1.0
# The operating system or the desktop shell started what is below these, so a
# chain of parents ends here.
_OS_ROOTS = frozenset({
    "system", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe",
    "svchost.exe", "explorer.exe", "launchd", "systemd", "init",
})


def busy_seconds() -> float:
    """CPU seconds this machine has spent on anything but idling, all cores together."""
    times = psutil.cpu_times()
    return times.user + times.system


def parent_of(row: ProcessRow, by_pid: Dict[int, ProcessRow]) -> Optional[ProcessRow]:
    parent = by_pid.get(row.ppid)
    # Windows reuses pids: a "parent" younger than its child is another process.
    if parent is None or parent.pid == row.pid or parent.created > row.created:
        return None
    return parent


def _chain(row: ProcessRow, by_pid: Dict[int, ProcessRow]) -> List[ProcessRow]:
    """``row`` and its parents, nearest first."""
    chain, seen = [row], {row.pid}
    while (above := parent_of(chain[-1], by_pid)) is not None and above.pid not in seen:
        chain.append(above)
        seen.add(above.pid)
    return chain


class OwnerBook:
    """What each process was found to be, kept until it ends: its parents are most
    likely still running when it is first seen. Not thread-safe."""

    def __init__(self, facts: ProcessFacts) -> None:
        self._facts = facts
        self._apps: Dict[Tuple[int, float], str] = {}

    def _app_or_not(self, row: ProcessRow, by_pid: Dict[int, ProcessRow]) -> str:
        """``app`` when it or a parent runs in a git checkout, ``unknown`` when a
        folder on the way was refused, else ``other``."""
        if row.key not in self._apps:
            kind = OTHER
            for link in _chain(row, by_pid):
                if link.name.lower() in _OS_ROOTS:
                    break
                inside = self._facts.in_checkout(link)
                if inside:
                    kind = APP
                    break
                if inside is None:
                    kind = UNKNOWN
            self._apps[row.key] = kind
        return self._apps[row.key]

    def kinds(self, rows: List[ProcessRow], in_lane: Set[int],
              jobs: RunningJobs) -> Tuple[Dict[int, str], bool]:
        """``(pid -> owner kind, whether some Job's CPU is filed as unknown)``."""
        by_pid = {row.pid: row for row in rows}
        out: Dict[int, str] = {}
        hidden_job = False
        for row in rows:
            chain = _chain(row, by_pid)
            if any(link.pid in jobs.roots and abs(jobs.roots[link.pid] - link.created) <= _SAME_START_S
                   for link in chain):
                out[row.pid] = JOB
            elif not jobs.complete and any(self._facts.is_job_executor(link) for link in chain):
                out[row.pid], hidden_job = UNKNOWN, True
            elif row.pid in in_lane:
                out[row.pid] = LANE
            else:
                out[row.pid] = self._app_or_not(row, by_pid)
        live = {row.key for row in rows}
        self._apps = {key: kind for key, kind in self._apps.items() if key in live}
        return out, hidden_job


def cpu_reading(cpu_s: Optional[float], seconds: float, cores: int) -> Dict[str, Any]:
    """CPU seconds as a share of the whole machine, never over 100, with the cores that is."""
    if cpu_s is None:
        return {"cpu_percent": None, "cores_used": None, "cores": cores}
    used = min(float(cores), max(0.0, cpu_s) / seconds)
    return {"cpu_percent": round(100.0 * used / cores, 1), "cores_used": round(used, 1), "cores": cores}


def split(used: Dict[int, Optional[float]], kinds: Dict[int, str], hidden_job: bool,
          busy_s: float, window_s: float, cores: int) -> Dict[str, Any]:
    """``{"machine": reading, "owners": {kind: reading}}`` for one window.
    ``used`` is each pid's CPU seconds in it, ``None`` where not known."""
    capacity = window_s * cores
    busy = min(capacity, max(0.0, busy_s))
    spent: Dict[str, Optional[float]] = dict.fromkeys((LANE, JOB, APP, OTHER, UNKNOWN), 0.0)
    for pid, seconds in used.items():
        kind = kinds[pid]
        total = spent[kind]
        spent[kind] = None if seconds is None or total is None else total + seconds
    seen = sum(value for value in spent.values() if value is not None)
    # Both clocks are read a moment before the table, so a full machine can read slightly over.
    if seen > capacity:
        spent = {kind: None if value is None else value * capacity / seen for kind, value in spent.items()}
        seen = capacity
    whole = None not in spent.values()
    if hidden_job:
        spent[JOB] = None
    spent["unseen"] = max(0.0, busy - seen) if whole else None
    spent["idle"] = capacity - max(busy, seen)
    return {"machine": cpu_reading(busy, window_s, cores),
            "owners": {kind: cpu_reading(value, window_s, cores) for kind, value in spent.items()}}
