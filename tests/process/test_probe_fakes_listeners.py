"""The listener scan and force-kill, pinned on every platform with fake probes.

``psutil.net_connections``, ``netstat``, ``lsof``, ``taskkill`` and ``os.kill``
are all faked, so each platform's shape is checked wherever the tests run and no
process is ever signalled.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import List, Optional

import psutil
import pytest

from src.process import server_process as sp

# `netstat -ano -p TCP`: only LISTENING rows count, a TIME_WAIT row has PID 0.
WINDOWS_NETSTAT = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:8020           0.0.0.0:0              LISTENING       512
  TCP    127.0.0.1:8021         0.0.0.0:0              LISTENING       4242
  TCP    127.0.0.1:8021         127.0.0.1:50310        ESTABLISHED     4242
  TCP    127.0.0.1:50311        127.0.0.1:8022         TIME_WAIT       0
"""

# `lsof -nP -iTCP -sTCP:LISTEN -FpPn`: one field per line, a pid row then its sockets.
MACOS_LSOF = "p512\nf5\nPTCP\nn*:8020\np4242\nf3\nPTCP\nn127.0.0.1:8021\nf4\nPTCP\nn[::1]:8021\n"
LINUX_LSOF = "p512\nf6\nPTCP\nn*:8020\np4242\nf3\nPTCP\nn127.0.0.1:8021\n"

EXPECTED = {8020: [512], 8021: [4242]}


def _listen(port: int, pid: Optional[int]) -> SimpleNamespace:
    return SimpleNamespace(status=psutil.CONN_LISTEN, laddr=SimpleNamespace(port=port), pid=pid)


def _refused(**_kwargs: object) -> None:
    """What macOS answers ``net_connections`` without root."""
    raise psutil.AccessDenied()


def _fake_run(monkeypatch, stdout: str = "", returncode: int = 0, stderr: str = "") -> List[list]:
    calls: List[list] = []

    def run(command, **_kwargs):
        calls.append(list(command))
        return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)

    monkeypatch.setattr(sp.subprocess, "run", run)
    return calls


@pytest.mark.parametrize(
    ("platform", "output", "tool"),
    [
        pytest.param("win32", WINDOWS_NETSTAT, "netstat", id="windows"),
        pytest.param("darwin", MACOS_LSOF, "lsof", id="macos"),
        pytest.param("linux", LINUX_LSOF, "lsof", id="linux"),
    ],
)
def test_a_refused_psutil_scan_reads_the_platform_tool(platform, output, tool, monkeypatch):
    monkeypatch.setattr(sp.sys, "platform", platform)
    monkeypatch.setattr(psutil, "net_connections", _refused)
    calls = _fake_run(monkeypatch, output)

    snapshot = sp.snapshot_listening_pids()

    assert snapshot == EXPECTED
    assert sp.snapshot_is_known(snapshot)
    assert [c[0] for c in calls] == [tool]


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_a_missing_tool_is_unknown_never_nothing_listening(platform, monkeypatch):
    def missing(*_args, **_kwargs):
        raise FileNotFoundError("not installed")

    monkeypatch.setattr(sp.sys, "platform", platform)
    monkeypatch.setattr(psutil, "net_connections", _refused)
    monkeypatch.setattr(sp.subprocess, "run", missing)

    snapshot = sp.snapshot_listening_pids()

    assert snapshot == {}
    assert not sp.snapshot_is_known(snapshot)


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_psutil_rows_answer_without_a_spawn(platform, monkeypatch):
    """Linux hides the PID of another user's socket: that row names no holder."""
    rows = [_listen(8020, 512), _listen(8021, 4242), _listen(8022, None)]
    monkeypatch.setattr(sp.sys, "platform", platform)
    monkeypatch.setattr(psutil, "net_connections", lambda **_k: rows)
    calls = _fake_run(monkeypatch)

    assert sp.snapshot_listening_pids() == EXPECTED
    assert calls == []


def test_a_linux_scan_with_every_pid_hidden_falls_back_to_lsof(monkeypatch):
    monkeypatch.setattr(sp.sys, "platform", "linux")
    monkeypatch.setattr(psutil, "net_connections", lambda **_k: [_listen(8021, None)])
    _fake_run(monkeypatch, LINUX_LSOF)

    assert sp.snapshot_listening_pids() == EXPECTED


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
