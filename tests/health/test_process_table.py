"""The process table on each platform, and the per-process facts, with no live process read."""

from __future__ import annotations

import ctypes
import os
from types import SimpleNamespace

import psutil
import pytest

from src.health import process_table
from src.health.process_table import ProcessFacts, ProcessRow

EPOCH_TICKS = 11_644_473_600 * 10_000_000


def _record(names: list, *, step: int, pid: int, ppid: int, name: str, created_s: int, cpu_ticks: int) -> bytes:
    text = ctypes.create_unicode_buffer(name)
    names.append(text)
    packed = process_table._RECORD.pack(step, 5000, EPOCH_TICKS + created_s * 10_000_000, cpu_ticks, cpu_ticks,
                                        len(name) * 2, ctypes.addressof(text) if name else 0, pid, ppid)
    return packed.ljust(256, b"\0")


def test_windows_reads_parent_time_cpu_and_memory_from_the_kernel_table(monkeypatch):
    names: list = []
    table = (_record(names, step=256, pid=0, ppid=0, name="", created_s=0, cpu_ticks=9)
             + _record(names, step=0, pid=42, ppid=7, name="app.exe", created_s=1000, cpu_ticks=15_000_000))
    monkeypatch.setattr(process_table.sys, "platform", "win32")
    monkeypatch.setattr(process_table.probes, "process_information", lambda: ctypes.create_string_buffer(table))

    # The idle process is left out: its CPU time is the time nothing ran.
    assert process_table.read_table() == [ProcessRow(42, 7, "app.exe", 1000.0, 3.0, 5000)]


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_elsewhere_an_unreadable_process_keeps_its_row_with_unknown_values(platform, monkeypatch):
    def proc(pid, cpu, memory):
        return SimpleNamespace(info={"pid": pid, "ppid": 1, "name": "app", "create_time": 5.0,
                                     "cpu_times": cpu, "memory_info": memory})

    monkeypatch.setattr(process_table.sys, "platform", platform)
    monkeypatch.setattr(process_table.psutil, "process_iter", lambda attrs: [
        proc(7, SimpleNamespace(user=1.0, system=0.5), SimpleNamespace(rss=99)), proc(8, None, None)])

    assert process_table.read_table() == [ProcessRow(7, 1, "app", 5.0, 1.5, 99), ProcessRow(8, 1, "app", 5.0, None, None)]


def test_an_empty_table_is_a_failed_read(monkeypatch):
    monkeypatch.setattr(process_table.sys, "platform", "linux")
    monkeypatch.setattr(process_table.psutil, "process_iter", lambda attrs: [])

    with pytest.raises(OSError, match="empty"):
        process_table.read_table()


class _FakeProcess:
    """One process whose reads are counted, and refused while ``denied``."""

    def __init__(self, **answers) -> None:
        self.answers, self.reads, self.denied = answers, 0, False

    def _answer(self, what):
        self.reads += 1
        if self.denied:
            raise psutil.AccessDenied(1)
        return self.answers[what]

    def cmdline(self):
        return self._answer("cmdline")

    def environ(self):
        return self._answer("environ")

    def cwd(self):
        return self._answer("cwd")


def _row(name: str = "python.exe") -> ProcessRow:
    return ProcessRow(5, 1, name, 10.0, 0.0, 0)


def test_a_fact_is_read_once_until_the_process_ends_and_a_refused_one_again(monkeypatch):
    fake = _FakeProcess(environ={"APP_LAUNCHER_SESSION_ID": "s1", "OTHER": "x"})
    monkeypatch.setattr(process_table.psutil, "Process", lambda pid: fake)
    facts, row = ProcessFacts(), _row()

    fake.denied = True
    assert facts.stamped_session(row) is None
    fake.denied = False
    assert [facts.stamped_session(row) for _ in range(3)] == ["s1"] * 3
    assert fake.reads == 2

    facts.forget_ended([])
    facts.stamped_session(row)
    assert fake.reads == 3


@pytest.mark.parametrize(("name", "command", "host"), [
    ("pythonw.exe", ["pythonw.exe", "launcher.py", "session-host"], True),
    ("Python", ["python", "launcher.py", "tray"], False),
    ("node.exe", ["node", "session-host"], False),
])
def test_a_session_host_is_known_by_its_command(name, command, host, monkeypatch):
    monkeypatch.setattr(process_table.psutil, "Process", lambda pid: _FakeProcess(cmdline=command))

    assert ProcessFacts().is_session_host(_row(name)) is host


def test_a_detached_console_carries_its_session_on_its_command_line(monkeypatch):
    command = ["cmd", "/c", 'set "APP_LAUNCHER_SESSION_ID=ab12" && agent']
    monkeypatch.setattr(process_table.psutil, "Process", lambda pid: _FakeProcess(cmdline=command))

    assert ProcessFacts().detached_session(_row("cmd.exe")) == "ab12"
    assert ProcessFacts().detached_session(_row("bash.exe")) is None


def test_only_a_git_checkout_names_a_repo(tmp_path, monkeypatch):
    checkout = tmp_path / "app-wt-3"
    (checkout / ".git").mkdir(parents=True)
    for folder, expected in ((checkout, "app-wt-3"), (tmp_path, None)):
        fake = _FakeProcess(cwd=str(folder))
        monkeypatch.setattr(process_table.psutil, "Process", lambda pid, fake=fake: fake)
        assert ProcessFacts().checkout(_row()) == expected


@pytest.mark.windows_only
def test_the_kernel_table_agrees_with_psutil_on_this_process():
    """The record offsets are hand-written, so one live read pins them."""
    row = next(r for r in process_table._windows_rows() if r.pid == os.getpid())
    me = psutil.Process()
    cpu = me.cpu_times()

    assert (row.name.lower(), row.ppid) == (me.name().lower(), me.ppid())
    assert row.created == pytest.approx(me.create_time(), abs=0.01)
    assert row.cpu_s == pytest.approx(cpu.user + cpu.system, abs=0.5)
    assert 0 < row.memory <= me.memory_info().rss * 1.1
