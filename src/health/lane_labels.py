"""What the coding agents' own state files say about a lane: the issue it works
on and the gate it is running. Read-only.

Two launchers can run on one PC, each with its own state folder, so both are
read. A file that is there but unreadable makes its answer unknown, never "none".
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_WORKTREE = re.compile(r"(?P<repo>.+)-wt-(?P<issue>\d+)")
_GATES = "gate-inflight"


def state_dirs() -> List[Path]:
    """The state folders that exist here, the Lite launcher's first."""
    override = os.environ.get("COPILOT_HOOKS_STATE_DIR")
    copilot = Path(os.environ.get("COPILOT_HOME") or Path.home() / ".copilot")
    lite = [Path(override)] if override else [copilot / "app-launcher-lite-state", copilot / "hooks" / "state"]
    claude = Path(os.environ.get("CLAUDE_HOOKS_STATE_DIR") or Path.home() / ".claude" / "hooks" / "state")
    return [folder for folder in (*lite, claude) if folder.is_dir()]


def from_checkout(folder: Optional[str]) -> Tuple[Optional[str], Optional[int]]:
    """``"repo-wt-12"`` -> ``("repo", 12)``; any other folder is the repo itself."""
    found = _WORKTREE.fullmatch(folder or "")
    return (found["repo"], int(found["issue"])) if found else (folder, None)


@dataclass(frozen=True)
class GateMarker:
    pid: int
    started: float
    label: Optional[str]
    stage: Optional[str]


def _text(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and value else None


def _epoch(text: Any) -> float:
    return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()


class LaneLabels:
    """The state files, each re-read only when it changes."""

    def __init__(self, dirs: Optional[List[Path]] = None) -> None:
        self._dirs = dirs
        self._parsed: Dict[Path, Tuple[Tuple[int, int], Any]] = {}

    def _folders(self) -> List[Path]:
        return state_dirs() if self._dirs is None else self._dirs

    def _json(self, path: Path) -> Any:
        """The parsed file, ``None`` when it does not exist. Raises when it is unreadable."""
        try:
            stat = path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            if path not in self._parsed or self._parsed[path][0] != stamp:
                self._parsed[path] = (stamp, json.loads(path.read_text(encoding="utf-8-sig")))
        except FileNotFoundError:
            self._parsed.pop(path, None)
            return None
        return self._parsed[path][1]

    def issues(self) -> Dict[str, Tuple[str, int]]:
        """Session id -> ``(repo, issue)``, the newest claim of each session."""
        newest: Dict[str, Tuple[str, str, int]] = {}
        for folder in self._folders():
            try:
                rows = self._json(folder / "active-issues.json") or {}
                for row in rows.values():
                    session, repo, number = row.get("owner_session_id"), _text(row.get("repo")), row.get("number")
                    if session and repo and type(number) is int:
                        claim = (str(row.get("started_at") or ""), repo, number)
                        newest[session] = max(claim, newest.get(session, claim))
            except (OSError, ValueError, AttributeError) as exc:
                logger.debug("lane load: issue claims unreadable: %s", type(exc).__name__)
        return {session: (repo, number) for session, (_, repo, number) in newest.items()}

    def gates(self) -> Optional[List[GateMarker]]:
        """The gates running now; ``None`` when that cannot be told."""
        folders = self._folders()
        if not folders:
            return None
        markers: List[GateMarker] = []
        seen = set()
        try:
            for folder in folders:
                for path in (folder / _GATES).glob("*.json"):
                    seen.add(path)
                    row = self._json(path)
                    # Gone between the listing and the read: that gate has finished.
                    if row is not None:
                        markers.append(GateMarker(int(row["pid"]), _epoch(row["started"]),
                                                  _text(row.get("label")), _text(row.get("stage"))))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            logger.debug("lane load: gate markers unreadable: %s", type(exc).__name__)
            return None
        self._parsed = {path: kept for path, kept in self._parsed.items()
                        if path.parent.name != _GATES or path in seen}
        return markers
