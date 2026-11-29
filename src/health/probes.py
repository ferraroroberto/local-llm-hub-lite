"""The four machine readings, each taken in-process once per tick.

The machine this runs on is slow, so no reading spawns a tool (no PowerShell,
WMI, ``netstat`` or ``netsh``): commit charge is one ``GetPerformanceInfo``
call, the port table one ``psutil.net_connections`` call (the OS's own
endpoint tables), disk load one collection of the Windows performance
counters (PDH) over a query kept open between ticks, and per-process memory
one ``NtQuerySystemInformation`` call (psutil elsewhere).

A probe that cannot read raises: :class:`Unsupported` when the platform has no
such counter, :class:`Warming` when it needs a second tick, any other
exception when the read failed. The watch turns each into an ``unknown``
reading with its reason; a probe never returns a guessed value.
"""

from __future__ import annotations

import ctypes
import logging
import socket
import struct
import sys
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import psutil

logger = logging.getLogger(__name__)

_GIB = 1024 ** 3
# Windows' default dynamic port range. Reading the configured range takes
# ``netsh`` (a spawn per read), so the default stands in and the block says so.
DEFAULT_PORT_RANGE = (49152, 65535)
_TOP_HOLDERS = 5
_MB = 1024 ** 2
_TOP_MEMORY = 5
_SYSTEM_PROCESS_INFORMATION = 5
_STATUS_INFO_LENGTH_MISMATCH = 0xC0000004
# The fields read from one 64-bit SYSTEM_PROCESS_INFORMATION record (winternl.h):
# NextEntryOffset @0, ImageName.Length @56 and .Buffer @64, UniqueProcessId @80,
# PrivatePageCount @200 (bytes, despite the name). One unpack per record keeps
# a 1,000-process table cheap.
_PROCESS_RECORD = struct.Struct("<I52xH6xQ8xQ112xQ")


class Unsupported(Exception):
    """This platform has no such reading."""


class Warming(Exception):
    """The reading needs one more tick before it has a value."""


def _windows() -> bool:
    return sys.platform == "win32"


class _PerformanceInfo(ctypes.Structure):
    # PERFORMANCE_INFORMATION (psapi.h); the sizes are in pages.
    _fields_ = [("cb", ctypes.c_uint32)] + [(name, ctypes.c_size_t) for name in (
        "CommitTotal", "CommitLimit", "CommitPeak", "PhysicalTotal", "PhysicalAvailable",
        "SystemCache", "KernelTotal", "KernelPaged", "KernelNonpaged", "PageSize",
    )] + [("HandleCount", ctypes.c_uint32), ("ProcessCount", ctypes.c_uint32),
          ("ThreadCount", ctypes.c_uint32)]


def memory() -> Dict[str, Any]:
    """Commit charge against its limit, and available RAM."""
    if not _windows():
        raise Unsupported("commit charge is a Windows counter (GetPerformanceInfo); not read on this platform")
    info = _PerformanceInfo()
    info.cb = ctypes.sizeof(info)
    if not ctypes.WinDLL("psapi").GetPerformanceInfo(ctypes.byref(info), info.cb):
        raise OSError(f"GetPerformanceInfo failed (error {ctypes.get_last_error()})")
    page = info.PageSize
    commit, limit = info.CommitTotal * page, info.CommitLimit * page
    total, available = info.PhysicalTotal * page, info.PhysicalAvailable * page
    if not limit or not total:
        raise OSError("GetPerformanceInfo returned a zero commit limit or RAM total")
    return {
        "commit_gb": round(commit / _GIB, 1),
        "commit_limit_gb": round(limit / _GIB, 1),
        "commit_percent": round(100.0 * commit / limit, 1),
        "ram_available_gb": round(available / _GIB, 1),
        "ram_available_percent": round(100.0 * available / total, 1),
    }


Connections = Callable[[], Iterable[Any]]


class PortProbe:
    """Ephemeral ports in use per protocol, TCP TIME_WAIT and the top holders.

    The endpoint table and the name lookup are injectable so a test drives it
    with no socket open. Process names are cached by pid between ticks."""

    def __init__(self, connections: Optional[Connections] = None,
                 name_of: Optional[Callable[[int], str]] = None,
                 port_range: Tuple[int, int] = DEFAULT_PORT_RANGE) -> None:
        self._connections = connections or (lambda: psutil.net_connections(kind="inet"))
        self._name_of = name_of or _process_name
        self._range = port_range
        self._names: Dict[int, str] = {}

    def __call__(self) -> Dict[str, Any]:
        lo, hi = self._range
        used: Dict[str, set] = {"tcp": set(), "udp": set()}
        per_pid: Dict[int, Dict[str, int]] = {}
        time_wait = 0
        for conn in self._connections():
            proto = "tcp" if conn.type == socket.SOCK_STREAM else "udp"
            if proto == "tcp" and conn.status == psutil.CONN_TIME_WAIT:
                time_wait += 1
            port = conn.laddr.port if conn.laddr else None
            if port is None or not lo <= port <= hi:
                continue
            used[proto].add(port)
            if conn.pid:
                counts = per_pid.setdefault(conn.pid, {"tcp": 0, "udp": 0})
                counts[proto] += 1
        total = hi - lo + 1
        out: Dict[str, Any] = {
            proto: {"percent": round(100.0 * len(ports) / total, 1), "used": len(ports),
                    "total": total, "range": [lo, hi]}
            for proto, ports in used.items()
        }
        out["tcp"]["time_wait"] = time_wait
        out["top_holders"] = self._holders(per_pid)
        return out

    def _holders(self, per_pid: Dict[int, Dict[str, int]]) -> List[Dict[str, Any]]:
        top = sorted(per_pid.items(), key=lambda kv: kv[1]["tcp"] + kv[1]["udp"], reverse=True)[:_TOP_HOLDERS]
        self._names = {pid: self._names[pid] for pid, _ in top if pid in self._names}
        rows = []
        for pid, counts in top:
            if pid not in self._names:
                self._names[pid] = self._name_of(pid)
            rows.append({"name": self._names[pid], "pid": pid, "value": counts["tcp"] + counts["udp"],
                         "tcp": counts["tcp"], "udp": counts["udp"], "rate_per_hour": None})
        return rows


def _process_name(pid: int) -> str:
    try:
        return psutil.Process(pid).name()
    except (psutil.Error, OSError):
        return f"pid {pid}"


class DiskProbe:
    """Per physical disk: busy %, queue length and average ms per read and write.

    Read from the ``\\PhysicalDisk(*)`` performance counters (the ones Resource
    Monitor shows). A collection reads the kernel's performance data, not the
    disk, so it never adds load to what it measures. The first call only opens
    the window and raises :class:`Warming`."""

    def __init__(self) -> None:
        self._counters: Optional[Any] = None

    def __call__(self) -> List[Dict[str, Any]]:
        if not _windows():
            raise Unsupported("disk load is read from Windows performance counters; not read on this platform")
        if self._counters is None:
            from .pdh import DiskCounters
            self._counters = DiskCounters()
        rows = self._counters.collect()
        if rows is None:
            raise Warming("the first disk counter window is still open")
        return rows


ProcessTable = Callable[[], Iterable[Tuple[int, str, int]]]


def _windows_process_table() -> List[Tuple[int, str, int]]:
    """Every process as ``(pid, name, private bytes)``, from one kernel call.

    psutil reads private bytes by opening one process at a time, which takes
    seconds on a busy desktop and is refused for another user's processes."""
    if ctypes.sizeof(ctypes.c_void_p) != 8:
        raise Unsupported("private bytes are read from the 64-bit process table; this Python is 32-bit")
    query = ctypes.WinDLL("ntdll").NtQuerySystemInformation
    needed = ctypes.c_ulong(0)
    # About 1.6 MB at 1,000 processes: starting above that avoids a second call.
    buf = ctypes.create_string_buffer(1 << 21)
    for _ in range(5):
        status = query(_SYSTEM_PROCESS_INFORMATION, buf, len(buf), ctypes.byref(needed)) & 0xFFFFFFFF
        if status != _STATUS_INFO_LENGTH_MISMATCH:
            break
        # Processes start between calls, so leave headroom.
        buf = ctypes.create_string_buffer(needed.value + (1 << 16))
    if status:
        raise OSError(f"NtQuerySystemInformation failed: 0x{status:08X}")
    view = memoryview(buf)
    rows: List[Tuple[int, str, int]] = []
    offset = 0
    while True:
        next_offset, name_bytes, name_at, pid, private = _PROCESS_RECORD.unpack_from(view, offset)
        # Only the idle process carries no image name.
        name = ctypes.wstring_at(name_at, name_bytes // 2) if name_at else "System Idle Process"
        rows.append((pid, name, private))
        if not next_offset:
            return rows
        offset += next_offset


def _psutil_process_table() -> List[Tuple[int, str, int]]:
    """Every readable process as ``(pid, name, resident bytes)``; one this user
    may not read is left out."""
    rows = []
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        info = proc.info
        if info["memory_info"] is not None:
            rows.append((info["pid"], info["name"] or f"pid {info['pid']}", info["memory_info"].rss))
    return rows


def top_memory(table: Optional[ProcessTable] = None) -> List[Dict[str, Any]]:
    """The processes holding the most memory, largest first, ``value`` in MB:
    private bytes (the process's share of commit charge) on Windows, RSS
    elsewhere. A table with no process raises: it is a failed read."""
    rows = list((table or (_windows_process_table if _windows() else _psutil_process_table))())
    if not rows:
        raise OSError("the process table came back with no readable process")
    top = sorted(rows, key=lambda row: row[2], reverse=True)[:_TOP_MEMORY]
    return [{"name": name, "pid": pid, "value": round(size / _MB, 1), "rate_per_hour": None}
            for pid, name, size in top]


def default_probes() -> Dict[str, Callable[[], Any]]:
    """The live probes, keyed by the reading they feed."""
    return {"memory": memory, "ports": PortProbe(), "disk": DiskProbe(), "processes": top_memory}
