"""The machine-health port and process-name reads, pinned on every platform.

The endpoint table is faked in the shape each platform's psutil returns it, so
no socket or process is read.
"""

from __future__ import annotations

import socket
from types import SimpleNamespace
from typing import Optional

import psutil
import pytest

from src.health import probes


def _conn(port: int, pid: Optional[int], status: str = psutil.CONN_ESTABLISHED) -> SimpleNamespace:
    return SimpleNamespace(type=socket.SOCK_STREAM, status=status, laddr=SimpleNamespace(port=port), pid=pid)


@pytest.mark.parametrize(
    ("platform", "ownerless_pid", "name"),
    [
        # Windows files a TIME_WAIT endpoint under the idle process, PID 0.
        pytest.param("win32", 0, "llama-server.exe", id="windows"),
        # Linux reports no PID for a socket nobody holds, or another user's.
        pytest.param("linux", None, "llama-server", id="linux"),
        # macOS answers this only as root, and then in the same shape.
        pytest.param("darwin", None, "llama-server", id="macos-as-root"),
    ],
)
def test_a_socket_with_no_owner_is_counted_but_names_no_holder(platform, ownerless_pid, name, monkeypatch):
    monkeypatch.setattr(probes.sys, "platform", platform)
    rows = [_conn(50000, 4242), _conn(50001, ownerless_pid, psutil.CONN_TIME_WAIT)]
    probe = probes.PortProbe(connections=lambda: rows, name_of=lambda pid: name)

    got = probe()

    assert (got["tcp"]["used"], got["tcp"]["time_wait"]) == (2, 1)
    assert [(h["pid"], h["name"], h["tcp"]) for h in got["top_holders"]] == [(4242, name, 1)]


def test_macos_without_root_raises_rather_than_reading_no_ports(monkeypatch):
    def refused(**_kwargs: object) -> None:
        raise psutil.AccessDenied()

    monkeypatch.setattr(probes.sys, "platform", "darwin")
    monkeypatch.setattr(probes.psutil, "net_connections", refused)

    with pytest.raises(psutil.AccessDenied):
        probes.PortProbe()()


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_a_process_whose_name_cannot_be_read_is_labelled_by_pid(platform, monkeypatch):
    def refused(pid: int) -> None:
        raise psutil.AccessDenied(pid)

    monkeypatch.setattr(probes.sys, "platform", platform)
    monkeypatch.setattr(probes.psutil, "Process", refused)

    assert probes._process_name(4) == "pid 4"


@pytest.mark.parametrize("platform", ["darwin", "linux"])
@pytest.mark.parametrize("read", [probes.memory, probes.DiskProbe()], ids=["memory", "disk"])
def test_a_windows_counter_is_unsupported_elsewhere(platform, read, monkeypatch):
    monkeypatch.setattr(probes.sys, "platform", platform)

    with pytest.raises(probes.Unsupported):
        read()
