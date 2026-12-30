"""The top processes by memory: the ranking, its unknown state and each platform's read."""

from __future__ import annotations

import ctypes
import os
from types import SimpleNamespace

import psutil
import pytest

from src.health import probes
from src.health.watch import HealthWatch

from ._fakes import FakeClock, healthy_probes

MB = 1024 ** 2


def _payload(table) -> dict:
    clock = FakeClock()
    probe_map = {**healthy_probes(clock), "processes": lambda: probes.top_memory(table)}
    watch = HealthWatch(probe_map, clock=clock, host_id=lambda: "host-a")
    watch.tick()
    return watch.current()


def test_the_payload_carries_the_five_largest_processes():
    sizes = {11: 300, 12: 4096, 13: 1, 14: 900, 15: 2048, 16: 50, 17: 700}
    payload = _payload(lambda: [(pid, f"p{pid}.exe", mb * MB) for pid, mb in sizes.items()])

    rows = payload["offenders"]["memory_mb"]
    assert [(r["pid"], r["name"], r["value"]) for r in rows] == [
        (12, "p12.exe", 4096.0), (15, "p15.exe", 2048.0), (14, "p14.exe", 900.0),
        (17, "p17.exe", 700.0), (11, "p11.exe", 300.0)]
    assert payload["coverage"]["processes"] == "ok"
    assert payload["verdict"] == "ok", payload["findings"]


def _refused():
    raise OSError("NtQuerySystemInformation failed: 0xC0000022")


@pytest.mark.parametrize(("table", "words"), [
    pytest.param(_refused, "0xC0000022", id="the-read-fails"),
    pytest.param(lambda: [], "no readable process", id="nothing-readable"),
])
def test_a_failed_process_read_is_unknown_never_an_empty_list(table, words):
    payload = _payload(table)

    assert "memory_mb" not in payload["offenders"]
    assert payload["coverage"]["processes"] == "failed"
    assert payload["verdict"] == "unknown"
    finding = next(f for f in payload["findings"] if f["metric"] == "processes")
    assert finding["level"] == "unknown" and words in finding["reason"]


def test_a_stale_sample_names_no_process():
    clock = FakeClock()
    watch = HealthWatch(healthy_probes(clock), clock=clock, host_id=lambda: "host-a")
    watch.tick()
    clock.advance(3600)

    assert "memory_mb" not in watch.current()["offenders"]


def test_windows_ranks_the_kernel_table(monkeypatch):
    monkeypatch.setattr(probes.sys, "platform", "win32")
    monkeypatch.setattr(probes, "_windows_process_table", lambda: [(4, "System", MB), (4242, "a.exe", 3 * MB)])

    assert [(r["pid"], r["value"]) for r in probes.top_memory()] == [(4242, 3.0), (4, 1.0)]


def test_windows_reads_private_bytes_from_the_kernel_buffer(monkeypatch):
    text = ctypes.create_unicode_buffer("a.exe")
    table = (probes._PROCESS_RECORD.pack(256, 0, 0, 0, 5 * MB).ljust(256, b"\0")
             + probes._PROCESS_RECORD.pack(0, 10, ctypes.addressof(text), 4242, 3 * MB))
    monkeypatch.setattr(probes, "process_information", lambda: ctypes.create_string_buffer(table))

    assert probes._windows_process_table() == [(0, "System Idle Process", 5 * MB), (4242, "a.exe", 3 * MB)]


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_elsewhere_ranks_resident_memory_and_skips_the_unreadable(platform, monkeypatch):
    def proc(pid, name, rss):
        memory_info = None if rss is None else SimpleNamespace(rss=rss)
        return SimpleNamespace(info={"pid": pid, "name": name, "memory_info": memory_info})

    monkeypatch.setattr(probes.sys, "platform", platform)
    # psutil leaves ``memory_info`` None for a process this user may not read.
    monkeypatch.setattr(probes.psutil, "process_iter",
                        lambda attrs: [proc(1, "init", None), proc(7, "llama-server", 5 * MB), proc(8, "", MB)])

    assert [(r["pid"], r["name"], r["value"]) for r in probes.top_memory()] == [
        (7, "llama-server", 5.0), (8, "pid 8", 1.0)]


@pytest.mark.windows_only
def test_the_kernel_table_agrees_with_psutil_on_this_process():
    """The record offsets are hand-written, so one live read pins them."""
    rows = {pid: (name, size) for pid, name, size in probes._windows_process_table()}

    name, size = rows[os.getpid()]
    me = psutil.Process()
    assert name.lower() == me.name().lower()
    assert size == pytest.approx(me.memory_info().private, rel=0.1)
