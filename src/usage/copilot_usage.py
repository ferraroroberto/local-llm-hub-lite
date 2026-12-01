"""GitHub Copilot session usage, read from Copilot's own files on this computer.

Two sources, both read-only and never over the network:

* **Copilot CLI**: ``<copilot home>/session-state/<id>/events.jsonl``. A session
  records its request totals in ``session.shutdown``; the totals are running
  ones, so a resumed session's last record replaces the earlier ones.
* **VS Code Copilot Chat**:
  ``<VS Code user folder>/workspaceStorage/<hash>/chatSessions/<id>.jsonl``, a
  patch log in which each request carries its own id and timestamp.

A number that cannot be established is ``None`` (shown as unknown), never zero: a
missing folder, a folder with no session files, or a zero reached while a file was
unreadable or a session had not recorded its totals.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

_log = logging.getLogger(__name__)

WINDOW_DAYS = (7, 30)
_DAY_S = 86400


@dataclass(frozen=True)
class _Session:
    """What one session file holds, reduced to what the windows count."""

    # (epoch seconds, requests) pairs; empty for a session nothing was asked in.
    entries: Tuple[Tuple[float, int], ...] = ()
    # Asked something whose request total the file does not hold (yet).
    unrecorded: bool = False
    # Some of the file could not be understood, so its counts may be low.
    damaged: bool = False


# Parsed files keyed by path, valid while (mtime, size) holds.
_cache: Dict[Path, Tuple[Tuple[int, int], _Session]] = {}


def cli_session_dir() -> Path:
    home = os.environ.get("COPILOT_HOME")
    return (Path(home) if home else Path.home() / ".copilot") / "session-state"


def vscode_storage_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "Code" / "User" / "workspaceStorage"


def _json_lines(path: Path) -> Iterator[Optional[Dict[str, Any]]]:
    """Each non-blank line as an object, or ``None`` for one that is not."""
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                yield None
                continue
            yield obj if isinstance(obj, dict) else None


def _iso_epoch(value: Any) -> Optional[float]:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _shutdown_requests(event: Dict[str, Any]) -> Optional[int]:
    """The session's request total in one shutdown event; ``None`` if it holds none."""
    data = event.get("data")
    metrics = data.get("modelMetrics") if isinstance(data, dict) else None
    if not isinstance(metrics, dict):
        return None
    total = 0
    for model in metrics.values():
        requests = model.get("requests") if isinstance(model, dict) else None
        count = requests.get("count") if isinstance(requests, dict) else None
        if not isinstance(count, int):
            return None
        total += count
    return total


def _parse_cli(path: Path, mtime: float) -> _Session:
    last_ts: Optional[float] = None
    total: Optional[int] = None
    asked = unrecorded = damaged = False
    for event in _json_lines(path):
        if event is None:
            damaged = True
            continue
        ts = _iso_epoch(event.get("timestamp"))
        if ts is not None:
            last_ts = ts if last_ts is None else max(last_ts, ts)
        kind = event.get("type")
        if kind == "user.message":
            asked = unrecorded = True
        elif kind == "session.shutdown":
            requests = _shutdown_requests(event)
            if requests is None:
                damaged = True
            else:
                total, unrecorded = requests, False
    if not asked and not total:
        return _Session(damaged=damaged)
    entry = (mtime if last_ts is None else last_ts, total or 0)
    return _Session(entries=(entry,), unrecorded=unrecorded, damaged=damaged)


def _parse_vscode(path: Path, mtime: float) -> _Session:
    requests: Dict[str, float] = {}
    damaged = False
    for patch in _json_lines(path):
        if patch is None:
            damaged = True
            continue
        value = patch.get("v")
        # kind 0 is the whole session; a patch on ``requests`` appends to its list.
        if patch.get("kind") == 0:
            added = value.get("requests") if isinstance(value, dict) else None
        elif patch.get("k") == ["requests"]:
            added = value if isinstance(value, list) else [value]
        else:
            continue
        for request in added or []:
            if not isinstance(request, dict) or not request.get("requestId"):
                continue
            stamp = request.get("timestamp")
            ts = stamp / 1000 if isinstance(stamp, (int, float)) else mtime
            requests[str(request["requestId"])] = ts
    return _Session(entries=tuple((ts, 1) for ts in requests.values()), damaged=damaged)


def _cli_files(root: Path) -> Iterator[Path]:
    with os.scandir(root) as sessions:
        for session in sessions:
            if session.is_dir():
                yield Path(session.path) / "events.jsonl"


def _vscode_files(root: Path) -> Iterator[Path]:
    with os.scandir(root) as workspaces:
        for workspace in workspaces:
            if not workspace.is_dir():
                continue
            try:
                with os.scandir(Path(workspace.path) / "chatSessions") as chats:
                    found = [Path(c.path) for c in chats if c.name.endswith(".jsonl")]
            except FileNotFoundError:
                continue  # a workspace that never opened the chat
            yield from found


def _load(path: Path, parse: Callable[[Path, float], _Session], cutoff: float) -> Optional[_Session]:
    """The parsed session, or ``None`` when there is no file. Raises ``OSError``."""
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    # Nothing in a file untouched since before the widest window can count.
    if stat.st_mtime < cutoff:
        return _Session()
    key = (stat.st_mtime_ns, stat.st_size)
    cached = _cache.get(path)
    if cached and cached[0] == key:
        return cached[1]
    session = parse(path, stat.st_mtime)
    if session.damaged:
        _log.warning("⚠️ copilot usage: part of %s/%s was not understood", path.parent.name, path.name)
    _cache[path] = (key, session)
    return session


def _unknown(source_id: str, label: str, reason: str) -> Dict[str, Any]:
    return {
        "id": source_id,
        "label": label,
        "state": "unknown",
        "reason": reason,
        "windows": {str(d): {"sessions": None, "requests": None} for d in WINDOW_DAYS},
        "unreadable_files": 0,
        "sessions_without_totals": 0,
    }


def _read_source(
    source_id: str,
    label: str,
    root: Path,
    files: Callable[[Path], Iterator[Path]],
    parse: Callable[[Path, float], _Session],
    now: float,
) -> Dict[str, Any]:
    cutoff = now - max(WINDOW_DAYS) * _DAY_S
    sessions: List[_Session] = []
    unreadable = 0
    try:
        for path in files(root):
            try:
                session = _load(path, parse, cutoff)
            except OSError as exc:
                _log.warning("⚠️ copilot usage: cannot read a %s session file: %s", label, exc.strerror)
                unreadable += 1
                continue
            if session is not None:
                sessions.append(session)
    except FileNotFoundError:
        return _unknown(source_id, label, "no session folder found")
    except OSError as exc:
        _log.warning("⚠️ copilot usage: cannot list the %s session folder: %s", label, exc.strerror)
        return _unknown(source_id, label, "the session folder could not be read")
    if not sessions:
        reason = "the session files could not be read" if unreadable else "no session files found"
        return _unknown(source_id, label, reason)

    unreadable += sum(1 for s in sessions if s.damaged)
    windows: Dict[str, Dict[str, Optional[int]]] = {}
    for days in WINDOW_DAYS:
        since = now - days * _DAY_S
        inside = [(s, [n for ts, n in s.entries if ts >= since]) for s in sessions]
        inside = [(s, counts) for s, counts in inside if counts]
        count: Optional[int] = len(inside)
        requests: Optional[int] = sum(sum(counts) for _, counts in inside)
        if not count and unreadable:
            count = None
        if not requests and (unreadable or any(s.unrecorded for s, _ in inside)):
            requests = None
        windows[str(days)] = {"sessions": count, "requests": requests}
    without_totals = sum(
        1 for s in sessions if s.unrecorded and any(ts >= cutoff for ts, _ in s.entries)
    )
    return {
        "id": source_id,
        "label": label,
        "state": "ok",
        "reason": None,
        "windows": windows,
        "unreadable_files": unreadable,
        "sessions_without_totals": without_totals,
    }


def read_usage(
    cli_dir: Optional[Path] = None,
    vscode_dir: Optional[Path] = None,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Sessions and requests per source over the last 7 and 30 days."""
    now = time.time() if now is None else now
    return {
        "read_at": now,
        "sources": [
            _read_source("cli", "Copilot CLI", cli_dir or cli_session_dir(), _cli_files, _parse_cli, now),
            _read_source(
                "vscode", "VS Code chat", vscode_dir or vscode_storage_dir(), _vscode_files, _parse_vscode, now
            ),
        ],
    }
