"""Every process with its parent, start time, CPU time and memory, plus the few
facts about one process that lane attribution needs.

On Windows the whole table is one ``NtQuerySystemInformation`` call: psutil
opens each process in turn, which costs seconds of CPU on a busy desktop.
"""

from __future__ import annotations

import ctypes
import logging
import re
import struct
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Tuple

import psutil

from . import probes

logger = logging.getLogger(__name__)

# The launcher stamps each session's processes with this variable; children inherit it.
SESSION_VAR = "APP_LAUNCHER_SESSION_ID"
_SESSION_IN_COMMAND = re.compile(rf"\b{SESSION_VAR}=([\w-]+)")

# 64-bit SYSTEM_PROCESS_INFORMATION (winternl.h): NextEntryOffset @0,
# WorkingSetPrivateSize @8, CreateTime @32, UserTime @40, KernelTime @48,
# ImageName.Length @56 and .Buffer @64, UniqueProcessId @80,
# InheritedFromUniqueProcessId @88. Times are in 100 ns units.
_RECORD = struct.Struct("<I4xQ16xQQQH6xQ8xQQ")
_TICKS_PER_S = 10_000_000
_JOB_EXECUTOR = re.compile(r"launcher\.py run-job(?:\s|$)")
# 1601-01-01 (the FILETIME epoch) to 1970-01-01, in seconds.
_FILETIME_EPOCH_S = 11_644_473_600


class ProcessRow(NamedTuple):
    """One process. ``created`` (epoch seconds) with ``pid`` identifies it across pid
    reuse. ``cpu_s`` is user plus kernel time since its start; ``memory`` is the private
    working set in bytes on Windows (Task Manager's Memory), resident elsewhere. Either
    is ``None`` when it could not be read."""

    pid: int
    ppid: int
    name: str
    created: float
    cpu_s: Optional[float]
    memory: Optional[int]

    @property
    def key(self) -> Tuple[int, float]:
        return self.pid, self.created


def _windows_rows() -> List[ProcessRow]:
    view = memoryview(probes.process_information())
    rows: List[ProcessRow] = []
    offset = 0
    while True:
        step, memory, created, user, kernel, name_bytes, name_at, pid, ppid = _RECORD.unpack_from(view, offset)
        # Pid 0 is the idle process: its CPU time is the time nothing ran.
        if pid:
            name = ctypes.wstring_at(name_at, name_bytes // 2) if name_at else ""
            rows.append(ProcessRow(pid, ppid, name, created / _TICKS_PER_S - _FILETIME_EPOCH_S,
                                   (user + kernel) / _TICKS_PER_S, memory))
        if not step:
            return rows
        offset += step


def _psutil_rows() -> List[ProcessRow]:
    rows = []
    for proc in psutil.process_iter(["pid", "ppid", "name", "create_time", "cpu_times", "memory_info"]):
        info = proc.info
        cpu, memory = info["cpu_times"], info["memory_info"]
        rows.append(ProcessRow(info["pid"], info["ppid"] or 0, info["name"] or "", info["create_time"] or 0.0,
                               None if cpu is None else cpu.user + cpu.system,
                               None if memory is None else memory.rss))
    return rows


def read_table() -> List[ProcessRow]:
    """The live process table; an empty one raises, because it is a failed read."""
    rows = _windows_rows() if sys.platform == "win32" else _psutil_rows()
    if not rows:
        raise OSError("the process table came back empty")
    return rows


class ProcessFacts:
    """Per-process facts that never change while it runs, each read once and kept
    until the process ends. A refused read is ``None`` and is tried again next time."""

    def __init__(self) -> None:
        self._known: Dict[Tuple[str, int, float], Any] = {}

    def _once(self, fact: str, row: ProcessRow, read: Callable[[psutil.Process], Any]) -> Any:
        slot = (fact, row.pid, row.created)
        if slot not in self._known:
            try:
                self._known[slot] = read(psutil.Process(row.pid))
            except (psutil.Error, OSError) as exc:
                logger.debug("lane load: %s of pid %d unreadable: %s", fact, row.pid, type(exc).__name__)
                return None
        return self._known[slot]

    def is_session_host(self, row: ProcessRow) -> bool:
        """Whether this is a launcher's session host. Only a Python process is asked."""
        if not row.name.lower().startswith("python"):
            return False
        return bool(self._once("command", row, lambda proc: "session-host" in proc.cmdline()))

    def is_job_executor(self, row: ProcessRow) -> bool:
        """Whether this is the launcher's process that runs one Job."""
        if not row.name.lower().startswith("python"):
            return False
        return bool(self._once("executor", row,
                               lambda proc: bool(_JOB_EXECUTOR.search(" ".join(proc.cmdline())))))

    def in_checkout(self, row: ProcessRow) -> Optional[bool]:
        """Whether the process runs in a git checkout or a folder below one;
        ``None`` when its folder was refused."""

        def read(proc: psutil.Process) -> bool:
            folder = Path(proc.cwd())
            return any((at / ".git").exists() for at in (folder, *folder.parents))

        return self._once("inside", row, read)

    def stamped_session(self, row: ProcessRow) -> Optional[str]:
        """The session id in the process's environment; only that one variable is kept."""
        return self._once("session", row, lambda proc: proc.environ().get(SESSION_VAR, "")) or None

    def detached_session(self, row: ProcessRow) -> Optional[str]:
        """The session id a detached console sets on its own command line."""
        if row.name.lower() != "cmd.exe":
            return None

        def read(proc: psutil.Process) -> str:
            found = _SESSION_IN_COMMAND.search(" ".join(proc.cmdline()))
            return found.group(1) if found else ""

        return self._once("detached", row, read) or None

    def checkout(self, row: ProcessRow) -> Optional[str]:
        """The folder name of the git checkout the process runs in, never its path."""

        def read(proc: psutil.Process) -> str:
            folder = Path(proc.cwd())
            return folder.name if (folder / ".git").exists() else ""

        return self._once("checkout", row, read) or None

    def forget_ended(self, rows: Iterable[ProcessRow]) -> None:
        live = {row.key for row in rows}
        self._known = {slot: value for slot, value in self._known.items() if slot[1:] in live}
