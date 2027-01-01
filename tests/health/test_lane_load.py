"""Per-lane load: who owns a process, the share-of-machine sums, the heavy flag and unknowns."""

from __future__ import annotations

from typing import Dict, List, Optional

import httpx
import pytest
from fastapi.testclient import TestClient

from src.health import lanes
from src.health.jobs import OK, UNKNOWN, JobsReader, RunningJobs
from src.health.lane_labels import GateMarker
from src.health.process_table import ProcessRow
from src.host_profile import LaneLoadLimits

from ._fakes import FakeClock

MB = 1024 ** 2
HOST, ROOT, AGENT, GATE = 10, 20, 21, 22


class FakeFacts:
    """What each pid would answer, with no process opened."""

    def __init__(self, stamps: Dict[int, str], detached: Optional[Dict[int, str]] = None,
                 checkouts: Optional[Dict[int, str]] = None) -> None:
        self.stamps, self.detached, self.checkouts = stamps, detached or {}, checkouts or {}

    def is_session_host(self, row: ProcessRow) -> bool:
        return row.name == "session-host"

    def stamped_session(self, row: ProcessRow) -> Optional[str]:
        return self.stamps.get(row.pid)

    def detached_session(self, row: ProcessRow) -> Optional[str]:
        return self.detached.get(row.pid)

    def checkout(self, row: ProcessRow) -> Optional[str]:
        return self.checkouts.get(row.pid)

    def in_checkout(self, row: ProcessRow) -> Optional[bool]:
        return self.checkouts.get(row.pid) is not None

    def is_job_executor(self, row: ProcessRow) -> bool:
        return row.name == "executor"

    def forget_ended(self, rows) -> None:
        pass


class FakeLabels:
    def __init__(self, issues=None, gates: Optional[List[GateMarker]] = None) -> None:
        self._issues, self._gates = issues or {}, gates

    def issues(self):
        return self._issues

    def gates(self):
        return self._gates


def proc(pid: int, ppid: int, name: str = "app.exe", created: float = 100.0,
         cpu_s: Optional[float] = 0.0, memory: Optional[int] = MB) -> ProcessRow:
    return ProcessRow(pid, ppid, name, created, cpu_s, memory)


def tree(agent_cpu: Optional[float] = 0.0, gate_cpu: float = 0.0) -> List[ProcessRow]:
    """A session host, one lane of three processes, and one app outside it."""
    return [proc(GATE, AGENT, "semgrep.exe", 103, gate_cpu), proc(AGENT, ROOT, "agent.exe", 102, agent_cpu),
            proc(ROOT, HOST, "cmd.exe", 101), proc(HOST, 1, "session-host", 100), proc(50, 1, "browser.exe", 100)]


class Rig:
    """A watch on a fake table and clock; ``sample`` advances one interval first."""

    def __init__(self, facts: Optional[FakeFacts] = None, labels: Optional[FakeLabels] = None) -> None:
        self.clock = FakeClock()
        self.rows: List[ProcessRow] = []
        self.error: Optional[Exception] = None
        self.jobs = RunningJobs(OK)
        self.busy_s = 0.0
        self.watch = lanes.LaneWatch(self._table, facts or FakeFacts({ROOT: "s1"}), labels or FakeLabels(gates=[]),
                                     LaneLoadLimits(), cores=16, clock=self.clock,
                                     jobs=lambda: self.jobs, busy_s=lambda: self.busy_s)

    def _table(self) -> List[ProcessRow]:
        if self.error:
            raise self.error
        return self.rows

    def sample(self, rows: Optional[List[ProcessRow]] = None, seconds: float = 5.0) -> dict:
        self.clock.advance(seconds)
        self.rows = rows or []
        self.watch.tick()
        return self.watch.current()

    def busy(self, percent: float) -> dict:
        """One sample in which the lane used ``percent`` of all 16 cores."""
        self.used = getattr(self, "used", 0.0) + percent / 100 * 16 * 5
        return self.sample(tree(self.used))["lanes"][0]


def test_a_tool_started_by_the_gate_counts_for_its_lane():
    found, outside = lanes.group_by_lane(tree(), FakeFacts({ROOT: "s1"}))

    assert found["s1"].root.pid == ROOT
    assert {row.pid for row in found["s1"].rows} == {ROOT, AGENT, GATE}
    assert {row.pid for row in outside} == {HOST, 50}


@pytest.mark.parametrize("extra", [
    pytest.param(proc(30, 999, "tray.exe", 200), id="an-app-restarted-from-the-lane-kept-the-stamp"),
    pytest.param(proc(30, GATE, "old.exe", 50), id="a-reused-parent-pid"),
    pytest.param(proc(30, 30, "loop.exe", 50), id="its-own-parent"),
    pytest.param(proc(30, HOST, "git.exe", 200), id="the-session-hosts-own-helper"),
])
def test_a_process_with_no_lane_root_is_outside(extra):
    stamps = {ROOT: "s1", **({30: "s1"} if extra.name == "tray.exe" else {})}
    found, outside = lanes.group_by_lane([*tree(), extra], FakeFacts(stamps))

    assert 30 in {row.pid for row in outside}
    assert len(found["s1"].rows) == 3


def test_a_detached_console_is_a_lane_and_a_nested_session_joins_the_outer_one():
    rows = [*tree(), proc(60, 999, "cmd.exe", 100), proc(61, 60, "agent.exe", 101),
            proc(70, GATE, "session-host", 104), proc(71, 70, "stub.exe", 105)]
    found, _ = lanes.group_by_lane(rows, FakeFacts({ROOT: "s1", 71: "nested"}, detached={60: "s2"}))

    assert {row.pid for row in found["s2"].rows} == {60, 61}
    assert set(found) == {"s1", "s2"}
    assert 71 in {row.pid for row in found["s1"].rows}


def test_four_of_sixteen_cores_read_25_percent():
    rig = Rig()
    first = rig.sample(tree(agent_cpu=500.0, gate_cpu=7.0))
    assert first["reading"] == "warming"
    assert first["lanes"][0]["cpu_percent"] is None and first["lanes"][0]["memory_mb"] == 3.0

    lane = rig.sample(tree(agent_cpu=515.0, gate_cpu=12.0))["lanes"][0]
    assert (lane["cpu_percent"], lane["cores_used"], lane["core_count"]) == (25.0, 4.0, 16)
    assert (lane["memory_mb"], lane["processes"]) == (3.0, 3)


def test_the_share_never_exceeds_the_whole_machine():
    rig = Rig()
    rig.sample(tree())
    lane = rig.sample(tree(agent_cpu=5000.0))["lanes"][0]

    assert (lane["cpu_percent"], lane["cores_used"]) == (100.0, 16.0)


def test_a_process_started_inside_the_window_counts_and_a_reused_pid_starts_over():
    rig = Rig()
    rig.sample(tree(gate_cpu=900.0))
    born = rig.clock.now + 1
    rows = [row for row in tree() if row.pid != GATE] + [proc(GATE, AGENT, "node.exe", born, 8.0)]

    assert rig.sample(rows)["lanes"][0]["cores_used"] == 1.6


@pytest.mark.parametrize("rows", [
    pytest.param(tree(agent_cpu=None), id="cpu-time-refused"),
    pytest.param([*tree(), proc(23, AGENT, "late.exe", 104, 60.0)], id="an-older-process-first-seen-now"),
])
def test_an_unreadable_process_makes_the_lane_unknown_never_zero(rows):
    rig = Rig()
    rig.sample(tree())
    lane = rig.sample(rows)["lanes"][0]

    assert (lane["cpu_percent"], lane["cores_used"], lane["heavy"]) == (None, None, None)


def test_a_lane_is_heavy_only_after_the_whole_window():
    rig = Rig()
    rig.sample(tree())
    assert rig.busy(0)["heavy"] is False
    assert [rig.busy(40)["heavy"] for _ in range(7)] == [False] * 6 + [True]
    assert rig.busy(25)["heavy"] is False, "at the limit is not above it"
    assert rig.busy(40)["heavy"] is False, "a dip starts the window over"


def test_a_lane_already_busy_at_the_first_sample_is_not_called_light():
    rig = Rig()
    rig.sample(tree())

    assert [rig.busy(40)["heavy"] for _ in range(7)] == [None] * 6 + [True]


def test_a_failed_sample_leaves_heavy_open_until_the_window_is_read_again():
    rig = Rig()
    rig.sample(tree())
    rig.busy(40)
    rig.error = OSError("the table was refused")
    failed = rig.sample()
    assert (failed["reading"], failed["lanes"], failed["others"]) == ("failed", [], [])
    assert "refused" in failed["reason"]

    rig.error = None
    # The first good sample has no window yet, so its CPU is unknown too.
    assert [rig.busy(40)["heavy"] for _ in range(8)] == [None] * 7 + [True]


def test_an_old_sample_names_no_lane():
    rig = Rig()
    rig.sample(tree())
    rig.sample(tree())
    rig.clock.advance(60)

    body = rig.watch.current()
    assert (body["reading"], body["lanes"]) == ("stale", [])


@pytest.mark.parametrize(("claims", "checkout", "expected"), [
    pytest.param({"s1": ("app", 7)}, "other-wt-3", ("app", 7), id="the-claim-wins"),
    pytest.param({}, "app-wt-3", ("app", 3), id="the-worktree-name"),
    pytest.param({}, "app", ("app", None), id="a-primary-checkout"),
    pytest.param({}, None, ("unknown", None), id="nothing-known"),
])
def test_a_lane_carries_its_repo_and_issue(claims, checkout, expected):
    facts = FakeFacts({ROOT: "s1"}, checkouts={ROOT: checkout} if checkout else {})
    lane = Rig(facts, FakeLabels(claims, [])).sample(tree())["lanes"][0]

    assert (lane["repo"], lane["issue"]) == expected


@pytest.mark.parametrize(("markers", "expected"), [
    pytest.param([GateMarker(GATE, 104, "gate", "browser")], (True, "gate", "browser"), id="with-a-stage"),
    pytest.param([GateMarker(GATE, 104, "gate", None)], (True, "gate", None), id="no-stage-published"),
    pytest.param([GateMarker(50, 104, "gate", None)], (False, None, None), id="another-lanes-gate"),
    pytest.param([GateMarker(GATE, 10, "gate", None)], (False, None, None), id="a-dead-gates-reused-pid"),
    pytest.param(None, (None, None, None), id="markers-unreadable"),
])
def test_a_lane_names_the_gate_it_runs(markers, expected):
    lane = Rig(labels=FakeLabels(gates=markers)).sample(tree())["lanes"][0]

    assert (lane["gate"]["running"], lane["gate"]["label"], lane["gate"]["stage"]) == expected


def test_what_is_in_no_lane_is_labelled_by_its_own_name_or_unknown():
    rig = Rig()
    rig.sample([proc(50, 1, "browser.exe"), proc(51, 50, "browser.exe"), proc(52, 1, "")])
    body = rig.sample([proc(50, 1, "browser.exe", cpu_s=8.0), proc(51, 50, "browser.exe"), proc(52, 1, "")])

    assert body["lanes"] == []
    assert [(o["name"], o["processes"], o["cpu_percent"]) for o in body["others"]] == [
        ("browser.exe", 2, 10.0), ("unknown", 1, 0.0)]


def test_the_endpoint_serves_the_latest_reading(monkeypatch):
    from app_web.routers import machines
    from src.server import app

    rig = Rig()
    rig.sample(tree())
    rig.sample(tree(agent_cpu=20.0))
    monkeypatch.setattr(machines.lane_load, "WATCH", rig.watch)

    body = TestClient(app).get("/admin/api/machines/lanes").json()
    assert body["reading"] == "ok"
    assert (body["heavy_percent"], body["heavy_sustain_s"], body["interval_s"]) == (25.0, 30.0, 5.0)
    assert (body["lanes"][0]["session_id"], body["lanes"][0]["cpu_percent"]) == ("s1", 25.0)


def _machine_rows(agent: float, job: float, app: float, other: float) -> List[ProcessRow]:
    return [*tree(agent), proc(80, 999, "executor", 100), proc(81, 80, "job.exe", 101, job),
            proc(90, 999, "server.exe", 100, app), proc(91, 999, "tool.exe", 100, other)]


def _owner_percents(jobs: RunningJobs, rows: Optional[List[ProcessRow]] = None) -> dict:
    """One 5 s window of 16 cores: 20 busy seconds of the 80, of which 4+8+2+1 were read."""
    rig = Rig(FakeFacts({ROOT: "s1"}, checkouts={90: "app"}))
    rig.jobs = jobs
    rig.sample(_machine_rows(0, 0, 0, 0))
    rig.busy_s = 20.0
    body = rig.sample(rows or _machine_rows(4, 8, 2, 1))
    assert body["machine"] == {"cpu_percent": 25.0, "cores_used": 4.0, "cores": 16}
    return {kind: reading["cpu_percent"] for kind, reading in body["owners"].items()}


def test_the_machine_is_split_by_owner():
    assert _owner_percents(RunningJobs(OK, {81: 101})) == {
        "lane": 5.0, "job": 10.0, "app": 2.5, "other": 1.2, "unknown": 0.0, "unseen": 6.2, "idle": 75.0}


def test_a_job_the_launcher_could_not_list_is_unknown_never_zero():
    owners = _owner_percents(RunningJobs(UNKNOWN))

    assert (owners["job"], owners["unknown"]) == (None, 10.0)


def test_an_unread_process_leaves_its_owner_and_the_unseen_share_unknown():
    rows = [row._replace(cpu_s=None) if row.pid == 90 else row for row in _machine_rows(4, 8, 2, 1)]
    owners = _owner_percents(RunningJobs(OK, {81: 101}), rows)

    assert (owners["app"], owners["unseen"], owners["lane"], owners["idle"]) == (None, None, 5.0, 75.0)


@pytest.mark.parametrize("seconds", [pytest.param(5.0, id="warming"), pytest.param(60.0, id="stale")])
def test_no_totals_without_a_usable_sample(seconds):
    rig = Rig()
    rig.sample(tree())
    if seconds > 5:
        rig.sample(tree())
        rig.clock.advance(seconds)
    body = rig.watch.current()

    assert (body["machine"], body["owners"]) == (None, None)


def test_the_running_jobs_are_read_from_the_launcher_and_a_failure_is_unknown():
    answers = [httpx.Response(200, json={"jobs": [{"pid": 81, "pid_create_time": 101.5}], "unconfirmed": 0}),
               httpx.Response(500)]
    clock = FakeClock()
    reader = JobsReader("https://launcher.test", transport=httpx.MockTransport(lambda _: answers.pop(0)),
                        steady=clock)

    assert reader.read() == RunningJobs(OK, {81: 101.5})
    assert reader.read() == RunningJobs(UNKNOWN, {81: 101.5})
    clock.advance(5)
    assert reader.read().state == UNKNOWN and not answers, "not asked again before the retry time"
