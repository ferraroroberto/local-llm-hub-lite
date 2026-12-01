"""The listener readers and force-kill, pinned on every platform with fake probes.

The scan is faked through the vendored scanner's ``runner`` and ``platform``
seams, and ``taskkill`` and ``os.kill`` are faked too, so each platform's shape
is checked wherever the tests run and no process is ever signalled.
"""

from __future__ import annotations

import subprocess
import sys
from functools import partial
from types import SimpleNamespace
from typing import Dict, List, Sequence, Tuple

import psutil
import pytest

from src.ports_scan import Reason, ScanUnknown, scan_listeners
from src.process import backend_process as bp
from src.process import server_process as sp
from src.process.serving_state import ServingState

# `netstat -ano`: a listening row has an unconnected foreign address.
WINDOWS_NETSTAT = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:8020           0.0.0.0:0              LISTENING       512
  TCP    127.0.0.1:8021         0.0.0.0:0              LISTENING       4242
  TCP    [::1]:8021             [::]:0                 LISTENING       4242
  TCP    127.0.0.1:8021         127.0.0.1:50310        ESTABLISHED     4242
  TCP    127.0.0.1:50311        127.0.0.1:8022         TIME_WAIT       0
"""
WINDOWS_IDLE = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    127.0.0.1:50311        127.0.0.1:8022         TIME_WAIT       0
"""

# The socket tables name no owner: `netstat -an -p tcp` on macOS, `ss -ltn` on Linux.
MACOS_HEADER = (
    "Active Internet connections (including servers)\n"
    "Proto Recv-Q Send-Q  Local Address          Foreign Address        (state)\n"
)
MACOS_TABLE = MACOS_HEADER + (
    "tcp4       0      0  *.8020                 *.*                    LISTEN\n"
    "tcp4       0      0  127.0.0.1.8021         *.*                    LISTEN\n"
)
MACOS_SYSTEM_ROW = "tcp4       0      0  *.22                   *.*                    LISTEN\n"
LINUX_HEADER = "State  Recv-Q Send-Q Local Address:Port  Peer Address:Port\n"
LINUX_TABLE = LINUX_HEADER + (
    "LISTEN 0      4096         0.0.0.0:8020       0.0.0.0:*\n"
    "LISTEN 0      4096       127.0.0.1:8021       0.0.0.0:*\n"
)
LINUX_SYSTEM_ROW = "LISTEN 0      4096         0.0.0.0:22         0.0.0.0:*\n"
# `lsof -F pn`: one field per line, a pid row then its sockets.
LSOF = "p512\nf5\nn*:8020\np4242\nf3\nn127.0.0.1:8021\n"
# A socket with no port, as each macOS tool prints it. Built from the tools' output
# format, not recorded from a machine.
MACOS_NO_PORT_ROW = "tcp4       0      0  *.*                    *.*                    LISTEN\n"
LSOF_NO_PORT = "f7\nn*:*\n"

EXPECTED = {8020: [512], 8021: [4242]}

POSIX = [
    pytest.param("darwin", "netstat", MACOS_HEADER, MACOS_TABLE, MACOS_SYSTEM_ROW, id="macos"),
    pytest.param("linux", "ss", LINUX_HEADER, LINUX_TABLE, LINUX_SYSTEM_ROW, id="linux"),
]


def _fake_scan(monkeypatch, platform: str, answers: Dict[str, Tuple[int, str]]) -> List[str]:
    """Give the scanner ``(exit code, stdout)`` per command; returns the commands run."""
    calls: List[str] = []

    def runner(argv: Sequence[str], _timeout: float) -> subprocess.CompletedProcess:
        calls.append(argv[0])
        code, out = answers[argv[0]]
        return subprocess.CompletedProcess(list(argv), code, out, "")

    monkeypatch.setattr(sp, "scan_listeners", partial(scan_listeners, runner=runner, platform=platform))
    return calls


def _fake_run(monkeypatch, returncode: int = 0, stderr: str = "") -> List[list]:
    calls: List[list] = []

    def run(command, **_kwargs):
        calls.append(list(command))
        return SimpleNamespace(stdout="", stderr=stderr, returncode=returncode)

    monkeypatch.setattr(sp.subprocess, "run", run)
    return calls


def _assert_unknown(snapshot: dict) -> None:
    assert snapshot == {}
    assert not sp.snapshot_is_known(snapshot)


def test_a_failed_netstat_is_unknown_never_nothing_listening(monkeypatch):
    """Faked at the OS boundary: no in-process reading or spawn can answer."""

    def refused(**_kwargs: object) -> None:
        raise psutil.AccessDenied()

    def failed(command, **_kwargs):
        return subprocess.CompletedProcess(command, 1, "", "")

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(psutil, "net_connections", refused)
    monkeypatch.setattr(subprocess, "run", failed)

    _assert_unknown(sp.snapshot_listening_pids())


@pytest.mark.parametrize(
    ("platform", "answers", "ran"),
    [
        pytest.param("win32", {"netstat": (0, WINDOWS_NETSTAT)}, ["netstat"], id="windows"),
        pytest.param("darwin", {"netstat": (0, MACOS_TABLE), "lsof": (0, LSOF)}, ["netstat", "lsof"], id="macos"),
        pytest.param("linux", {"ss": (0, LINUX_TABLE), "lsof": (0, LSOF)}, ["ss", "lsof"], id="linux"),
    ],
)
def test_one_scan_answers_every_port(platform, answers, ran, monkeypatch):
    calls = _fake_scan(monkeypatch, platform, answers)

    snapshot = sp.snapshot_listening_pids([8020, 8021])

    assert snapshot == EXPECTED
    assert sp.snapshot_is_known(snapshot)
    assert calls == ran


def test_windows_with_nothing_listening_is_a_known_empty_answer(monkeypatch):
    _fake_scan(monkeypatch, "win32", {"netstat": (0, WINDOWS_IDLE)})

    snapshot = sp.snapshot_listening_pids([8021])

    assert snapshot == {}
    assert sp.snapshot_is_known(snapshot)
    assert sp.find_port_pids(8021) == []


@pytest.mark.parametrize(("platform", "table", "header", "_rows", "_system"), POSIX)
def test_posix_with_nothing_listening_is_known_and_asks_no_lsof(
    platform, table, header, _rows, _system, monkeypatch
):
    calls = _fake_scan(monkeypatch, platform, {table: (0, header)})

    snapshot = sp.snapshot_listening_pids([8021])

    assert snapshot == {}
    assert sp.snapshot_is_known(snapshot)
    assert calls == [table]


@pytest.mark.parametrize(("platform", "table", "_header", "rows", "_system"), POSIX)
def test_posix_lsof_exit_1_with_a_listening_port_is_unknown(
    platform, table, _header, rows, _system, monkeypatch
):
    """lsof exits 1 for "nothing matched" too, so the socket table decides."""
    _fake_scan(monkeypatch, platform, {table: (0, rows), "lsof": (1, "")})

    _assert_unknown(sp.snapshot_listening_pids([8021]))
    assert sp.find_port_pids(8021) is None


@pytest.mark.parametrize(("platform", "table", "_header", "rows", "system"), POSIX)
def test_posix_another_users_port_leaves_the_asked_ports_known(
    platform, table, _header, rows, system, monkeypatch
):
    """The machine-wide scan is partial; each asked port is then read on its own."""
    _fake_scan(monkeypatch, platform, {table: (0, rows + system), "lsof": (1, LSOF)})

    snapshot = sp.snapshot_listening_pids([8020, 8021])

    assert snapshot == EXPECTED
    assert sp.snapshot_is_known(snapshot)
    _assert_unknown(sp.snapshot_listening_pids())
    _assert_unknown(sp.snapshot_listening_pids([8021, 22]))
    assert sp.find_port_pids(8021) == [4242]
    assert sp.find_port_pids(22) is None


@pytest.mark.parametrize(
    ("table", "owners"),
    [
        pytest.param(MACOS_TABLE + MACOS_NO_PORT_ROW, LSOF, id="netstat"),
        pytest.param(MACOS_TABLE, LSOF + LSOF_NO_PORT, id="lsof"),
    ],
)
def test_macos_socket_with_no_port_leaves_the_listeners_readable(table, owners, monkeypatch):
    """It listens on no port, so it must not turn every other port unknown."""
    _fake_scan(monkeypatch, "darwin", {"netstat": (0, table), "lsof": (0, owners)})
    model = SimpleNamespace(id="stub-macos", engine="llama-server", port=8021, virtual=False)

    snapshot = sp.snapshot_listening_pids([8021])
    assert snapshot == EXPECTED
    assert sp.find_port_pids(8021) == [4242]

    monkeypatch.setattr(bp, "holder_confirmed", lambda _model, _pid: False)
    stranger = bp.serving(model, True, snapshot)  # type: ignore[arg-type]
    assert stranger.state is ServingState.UNKNOWN
    assert stranger.reason == "port holder is not this model's server binary"

    monkeypatch.setattr(bp, "holder_confirmed", lambda _model, _pid: None)
    unreadable = bp.serving(model, True, snapshot)  # type: ignore[arg-type]
    assert unreadable.state is ServingState.UNKNOWN
    assert unreadable.reason == "port holder's identity could not be confirmed"


def test_macos_unreadable_row_still_fails_the_snapshot(monkeypatch):
    broken = MACOS_TABLE + "tcp4       0      0  garbled                *.*                    LISTEN\n"
    _fake_scan(monkeypatch, "darwin", {"netstat": (0, broken), "lsof": (0, LSOF)})

    _assert_unknown(sp.snapshot_listening_pids([8021]))
    assert sp.find_port_pids(8021) is None


@pytest.mark.parametrize(("platform", "tool"), [("win32", "netstat"), ("darwin", "netstat"), ("linux", "ss")])
def test_an_answer_with_no_listing_says_what_the_command_gave(platform, tool):
    """On a host only CI reaches, the detail is the evidence of why no listener was seen."""

    def runner(argv: Sequence[str], _timeout: float) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(list(argv), 0, "", "a warning\nsecond line\n")

    result = scan_listeners(runner=runner, platform=platform)

    assert isinstance(result, ScanUnknown) and result.reason is Reason.UNPARSEABLE
    account = "(exit 0, 0 line(s), stderr: a warning)"
    expected = f"{tool} printed no socket listing {account}"
    if platform == "darwin":  # an empty netstat table is asked of nettop, and both are named
        expected = f"netstat printed nothing {account}; nettop printed no socket listing {account}"
    assert result.detail == expected


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_a_missing_tool_is_unknown_never_nothing_listening(platform, monkeypatch):
    def missing(_argv: Sequence[str], _timeout: float) -> subprocess.CompletedProcess:
        raise FileNotFoundError("not installed")

    monkeypatch.setattr(sp, "scan_listeners", partial(scan_listeners, runner=missing, platform=platform))

    _assert_unknown(sp.snapshot_listening_pids([8021]))
    assert sp.find_port_pids(8021) is None


def test_windows_kills_with_taskkill_and_reports_its_refusal(monkeypatch):
    monkeypatch.setattr(sp.sys, "platform", "win32")
    calls = _fake_run(monkeypatch, returncode=1, stderr="ERROR: Access is denied.\n")

    assert sp.kill_pid(4242) == (False, "ERROR: Access is denied.")
    assert calls == [["taskkill", "/F", "/PID", "4242"]]


@pytest.mark.parametrize("platform", ["darwin", "linux"])
@pytest.mark.parametrize(
    ("raised", "ok"),
    [
        pytest.param(None, True, id="killed"),
        pytest.param(ProcessLookupError(), True, id="already-gone"),
        pytest.param(PermissionError("not permitted"), False, id="another-users"),
    ],
)
def test_posix_kills_by_signal_without_a_spawn(platform, raised, ok, monkeypatch):
    sent: list = []

    def fake_kill(pid: int, sig: int) -> None:
        sent.append((pid, sig))
        if raised is not None:
            raise raised

    monkeypatch.setattr(sp.sys, "platform", platform)
    monkeypatch.setattr(sp.signal, "SIGKILL", 9, raising=False)  # Windows has no SIGKILL
    monkeypatch.setattr(sp.os, "kill", fake_kill)
    calls = _fake_run(monkeypatch)

    assert sp.kill_pid(4242)[0] is ok
    assert sent == [(4242, 9)]
    assert calls == []
