"""Which lane is using this machine: CPU, memory and process count per agent session.

A lane's root is the process a launcher's session host started for the session
(or the console of a detached session). Every process below it in the parent
chain belongs to that lane. The session stamp a process inherits is not enough
on its own: an app restarted from a lane keeps the stamp after it has left the
lane's tree, and would be charged to it for as long as it runs.

CPU is a share of the whole machine: 100% is every logical core busy. The
sampler only reads; it never signals, stops or starts a process.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import psutil

from src.host_profile import LaneLoadLimits, lane_load_limits

from .jobs import JobsReader, RunningJobs
from .lane_labels import GateMarker, LaneLabels, from_checkout
from .owners import JOB, OwnerBook, busy_seconds, parent_of, split
from .process_table import ProcessFacts, ProcessRow, read_table

logger = logging.getLogger(__name__)

INTERVAL_S = 5.0
STALE_AFTER_S = 3 * INTERVAL_S
BOOT_DELAY_S = 5.0
_TOP_OTHERS = 10
_MB = 1024 ** 2
# A gate writes its marker just after it starts, so a process created later than
# this past the marker's time only reuses the pid.
_MARKER_SLACK_S = 5.0


@dataclass
class Lane:
    """One session's root process and every process in its tree, the root included."""

    root: ProcessRow
    rows: List[ProcessRow] = field(default_factory=list)


def _session_started_at(row: ProcessRow, parent: Optional[ProcessRow], facts: ProcessFacts) -> Optional[str]:
    """The session id when ``row`` is the root of a lane."""
    if parent is None:
        return facts.detached_session(row)
    return facts.stamped_session(row) if facts.is_session_host(parent) else None


def group_by_lane(rows: List[ProcessRow], facts: ProcessFacts) -> Tuple[Dict[str, Lane], List[ProcessRow]]:
    """``(session id -> lane, the rows in no lane)``. A session started inside
    another lane's tree belongs to the outer lane."""
    by_pid = {row.pid: row for row in rows}
    session_of: Dict[int, Optional[str]] = {}
    lanes: Dict[str, Lane] = {}
    outside: List[ProcessRow] = []
    for row in rows:
        chain: List[ProcessRow] = []
        visiting: Set[int] = set()
        at: Optional[ProcessRow] = row
        while at is not None and at.pid not in session_of and at.pid not in visiting:
            chain.append(at)
            visiting.add(at.pid)
            at = parent_of(at, by_pid)
        session = session_of.get(at.pid) if at is not None else None
        for link in reversed(chain):
            if session is None:
                session = _session_started_at(link, parent_of(link, by_pid), facts)
                if session is not None:
                    lanes.setdefault(session, Lane(root=link))
            session_of[link.pid] = session
        if session is None:
            outside.append(row)
        else:
            lanes[session].rows.append(row)
    return lanes, outside


def _gate(lane: Lane, markers: Optional[List[GateMarker]]) -> Dict[str, Any]:
    """The gate running in this lane; ``running`` is ``None`` when it cannot be told."""
    if markers is None:
        return {"running": None, "label": None, "stage": None}
    created = {row.pid: row.created for row in lane.rows}
    mine = [m for m in markers if m.pid in created and created[m.pid] <= m.started + _MARKER_SLACK_S]
    if not mine:
        return {"running": False, "label": None, "stage": None}
    latest = max(mine, key=lambda marker: marker.started)
    return {"running": True, "label": latest.label, "stage": latest.stage}


def _by_load(row: Dict[str, Any]) -> Tuple[float, float]:
    """Heaviest first; an unread value sorts last."""
    return (-(row["cpu_percent"] if row["cpu_percent"] is not None else -1.0),
            -(row["memory_mb"] if row["memory_mb"] is not None else -1.0))


class LaneWatch:
    """The latest per-lane reading. The tick thread writes, request handlers read."""

    def __init__(self, table: Callable[[], List[ProcessRow]] = read_table, facts: Optional[ProcessFacts] = None,
                 labels: Optional[LaneLabels] = None, limits: Optional[LaneLoadLimits] = None,
                 cores: Optional[int] = None, clock: Callable[[], float] = time.time,
                 jobs: Optional[Callable[[], RunningJobs]] = None,
                 busy_s: Callable[[], float] = busy_seconds) -> None:
        self._table = table
        self._facts = facts or ProcessFacts()
        self._labels = labels or LaneLabels()
        self._limits = limits
        self._cores = cores
        self._clock = clock
        self._jobs = jobs or JobsReader().read
        self._busy = busy_s
        self._owners = OwnerBook(self._facts)
        self._lock = threading.Lock()
        # When the previous sample was taken, and each process's CPU seconds and
        # the machine's busy seconds then.
        self._previous: Optional[Tuple[float, Dict[Tuple[int, float], Optional[float]], float]] = None
        self._above_since: Dict[str, float] = {}
        # Lanes with an unread sample since they were last known to be below the limit.
        self._gap: Set[str] = set()
        self._latest: Dict[str, Any] = {"reading": "warming", "reason": "the first sample is not in yet",
                                        "ts": None, "lanes": [], "others": [],
                                        "machine": None, "owners": None}

    def _settings(self) -> LaneLoadLimits:
        if self._limits is None:
            try:
                self._limits = lane_load_limits()
            except (OSError, ValueError) as exc:
                logger.warning("⚠️ lane load: %s; using the defaults", exc)
                self._limits = LaneLoadLimits()
        return self._limits

    def _used(self, row: ProcessRow) -> Optional[float]:
        """CPU seconds since the previous sample; ``None`` when that is not known."""
        if self._previous is None or row.cpu_s is None:
            return None
        then, seen, _ = self._previous
        before = seen.get(row.key)
        if before is not None:
            return max(0.0, row.cpu_s - before)
        # Started since the previous sample, so all of its time falls in this window.
        return row.cpu_s if row.key not in seen and row.created >= then else None

    def _load(self, rows: List[ProcessRow], elapsed: Optional[float]) -> Dict[str, Any]:
        used = [self._used(row) for row in rows]
        memory = [row.memory for row in rows]
        busy: Optional[float] = None
        if elapsed and self._cores and None not in used:
            busy = min(float(self._cores), sum(u for u in used if u is not None) / elapsed)
        return {
            "cpu_percent": None if busy is None or not self._cores else round(100.0 * busy / self._cores, 1),
            "cores_used": None if busy is None else round(busy, 2),
            "core_count": self._cores,
            "memory_mb": None if None in memory else round(sum(m for m in memory if m is not None) / _MB, 1),
            "processes": len(rows),
        }

    def _heavy(self, session: str, percent: Optional[float], now: float) -> Dict[str, Any]:
        """``heavy`` is true once the share stayed above the limit for the whole window,
        and ``None`` while an unread sample leaves that open."""
        limits = self._settings()
        if percent is None:
            self._above_since.pop(session, None)
            self._gap.add(session)
            return {"heavy": None, "above_since": None}
        if percent <= limits.heavy_percent:
            self._above_since.pop(session, None)
            self._gap.discard(session)
            return {"heavy": False, "above_since": None}
        since = self._above_since.setdefault(session, now)
        if now - since >= limits.heavy_sustain_s:
            self._gap.discard(session)
            return {"heavy": True, "above_since": since}
        return {"heavy": None if session in self._gap else False, "above_since": since}

    def tick(self) -> Dict[str, Any]:
        """Take one sample. Blocking: run it in a worker thread. A failed read is
        kept as ``failed`` with no lanes, and the next good one starts over."""
        started, cpu_started = time.perf_counter(), time.thread_time()
        now = self._clock()
        try:
            if self._cores is None:
                self._cores = psutil.cpu_count(logical=True)
            busy = self._busy()
            body = self._sample(self._table(), now, busy)
        except Exception as exc:  # noqa: BLE001 — any failed read is an unknown reading, never a crash
            logger.info("ℹ️ lane load: reading failed: %r", exc)
            self._previous = None
            self._gap.update(self._above_since)
            self._above_since.clear()
            body = {"reading": "failed", "reason": str(exc) or type(exc).__name__, "lanes": [], "others": [],
                    "machine": None, "owners": None}
        body.update(ts=now, sample_ms=round((time.perf_counter() - started) * 1000.0, 1),
                    cpu_ms=round((time.thread_time() - cpu_started) * 1000.0, 1))
        with self._lock:
            self._latest = body
        return body

    def _sample(self, rows: List[ProcessRow], now: float, busy: float) -> Dict[str, Any]:
        elapsed = now - self._previous[0] if self._previous else None
        if elapsed is not None and elapsed <= 0:
            # The wall clock was set back: no window to divide by.
            self._previous, elapsed = None, None
        found, outside = group_by_lane(rows, self._facts)
        issues, markers = self._labels.issues(), self._labels.gates()
        kinds, hidden_job = self._owners.kinds(
            rows, {row.pid for lane in found.values() for row in lane.rows}, self._jobs())
        # A Job's processes are the Job's, even inside a session's tree.
        for lane in found.values():
            lane.rows = [row for row in lane.rows if kinds[row.pid] != JOB]
        found = {session: lane for session, lane in found.items() if lane.rows}
        totals: Dict[str, Any] = {"machine": None, "owners": None}
        if self._previous and elapsed and self._cores:
            used = {row.pid: self._used(row) for row in rows}
            totals = split(used, kinds, hidden_job, busy - self._previous[2], elapsed, self._cores)
        lanes = []
        for session, lane in found.items():
            repo, issue = issues.get(session) or from_checkout(self._facts.checkout(lane.root))
            load = self._load(lane.rows, elapsed)
            lanes.append({"session_id": session, "repo": repo or "unknown", "issue": issue, **load,
                          **self._heavy(session, load["cpu_percent"], now), "gate": _gate(lane, markers)})
        self._above_since = {s: since for s, since in self._above_since.items() if s in found}
        self._gap &= set(found)
        body = {"reading": "ok" if elapsed else "warming",
                "reason": None if elapsed else "CPU needs a second sample",
                "lanes": sorted(lanes, key=_by_load), "others": self._others(outside, elapsed), **totals}
        self._previous = (now, {row.key: row.cpu_s for row in rows}, busy)
        self._facts.forget_ended(rows)
        return body

    def _others(self, outside: List[ProcessRow], elapsed: Optional[float]) -> List[Dict[str, Any]]:
        by_name: Dict[str, List[ProcessRow]] = defaultdict(list)
        for row in outside:
            by_name[row.name or "unknown"].append(row)
        apps = [{"name": name, **self._load(rows, elapsed)} for name, rows in by_name.items()]
        return sorted(apps, key=_by_load)[:_TOP_OTHERS]

    def current(self) -> Dict[str, Any]:
        """The latest sample, from memory only. An old one is ``stale`` and names no lane."""
        with self._lock:
            body = dict(self._latest)
        age = None if body["ts"] is None else self._clock() - body["ts"]
        if age is not None and age > STALE_AFTER_S:
            body.update(reading="stale", reason=f"the last sample is {age:.0f} s old", lanes=[], others=[],
                        machine=None, owners=None)
        limits = self._settings()
        return {**body, "interval_s": INTERVAL_S, "core_count": self._cores,
                "heavy_percent": limits.heavy_percent, "heavy_sustain_s": limits.heavy_sustain_s}


WATCH = LaneWatch()


async def run_loop() -> None:
    """Sample forever on the fixed cadence, so a heavy lane is flagged with nobody watching."""
    from src.http.request_pools import HEALTH, run_in_pool

    await asyncio.sleep(BOOT_DELAY_S)
    while True:
        await run_in_pool(HEALTH, WATCH.tick)
        await asyncio.sleep(INTERVAL_S)
