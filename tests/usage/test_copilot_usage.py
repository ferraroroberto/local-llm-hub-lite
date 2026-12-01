"""Copilot usage read from fixture session folders (``src/usage/copilot_usage.py``)."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app_web import server as admin_server
from src.usage import copilot_usage

NOW = datetime(2026, 6, 30, 12, tzinfo=timezone.utc).timestamp()
DAY = 86400


def _event(kind: str, days_ago: float, **data) -> str:
    stamp = datetime.fromtimestamp(NOW - days_ago * DAY, tz=timezone.utc)
    return json.dumps({"type": kind, "timestamp": stamp.isoformat().replace("+00:00", "Z"), "data": data})


def _asked(days_ago: float) -> str:
    return _event("user.message", days_ago)


def _shutdown(days_ago: float, *counts: int) -> str:
    metrics = {f"model-{i}": {"requests": {"count": n}} for i, n in enumerate(counts)}
    return _event("session.shutdown", days_ago, modelMetrics=metrics)


def _write(path: Path, lines: list[str], days_ago: float = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.utime(path, (NOW - days_ago * DAY,) * 2)


def _read(tmp_path: Path) -> dict:
    body = copilot_usage.read_usage(tmp_path / "cli", tmp_path / "vscode", now=NOW)
    return {source["id"]: source for source in body["sources"]}


def _windows(source: dict) -> tuple:
    return tuple(
        (source["windows"][days]["sessions"], source["windows"][days]["requests"]) for days in ("7", "30")
    )


def test_counts_each_window_and_takes_a_resumed_sessions_running_total_once(tmp_path):
    cli = tmp_path / "cli"
    _write(cli / "two-models" / "events.jsonl", [_asked(1), _shutdown(1, 3, 2)])
    _write(cli / "resumed" / "events.jsonl", [_asked(3), _shutdown(3, 4), _asked(2), _shutdown(2, 6)])
    _write(cli / "older" / "events.jsonl", [_asked(20), _shutdown(20, 10)], days_ago=20)
    _write(cli / "too-old" / "events.jsonl", [_asked(40), _shutdown(40, 99)], days_ago=40)
    _write(cli / "opened-only" / "events.jsonl", [_event("session.start", 1), _shutdown(1)])
    (cli / "no-events-file").mkdir()

    chat = tmp_path / "vscode" / "hash" / "chatSessions" / "one.jsonl"
    first = {"requestId": "r1", "timestamp": int((NOW - 10 * DAY) * 1000)}
    second = {"requestId": "r2", "timestamp": int((NOW - DAY) * 1000)}
    _write(chat, [
        json.dumps({"kind": 0, "v": {"requests": [first]}}),
        json.dumps({"kind": 2, "k": ["requests"], "v": [second]}),
        json.dumps({"kind": 1, "k": ["requests", 1, "result"], "v": {}}),
    ])
    (tmp_path / "vscode" / "no-chat").mkdir()

    sources = _read(tmp_path)

    assert _windows(sources["cli"]) == ((2, 11), (3, 21))
    assert _windows(sources["vscode"]) == ((1, 1), (1, 2))
    for source in sources.values():
        assert (source["state"], source["unreadable_files"], source["sessions_without_totals"]) == ("ok", 0, 0)


def test_missing_or_empty_folders_are_unknown_never_zero(tmp_path):
    (tmp_path / "cli" / "no-events-file").mkdir(parents=True)

    sources = _read(tmp_path)

    assert (sources["cli"]["state"], sources["cli"]["reason"]) == ("unknown", "no session files found")
    assert (sources["vscode"]["state"], sources["vscode"]["reason"]) == ("unknown", "no session folder found")
    for source in sources.values():
        assert _windows(source) == ((None, None), (None, None))


def test_a_malformed_file_leaves_what_it_hides_unknown(tmp_path):
    broken = tmp_path / "cli" / "broken" / "events.jsonl"
    _write(broken, ["{not json"])

    source = _read(tmp_path)["cli"]
    assert _windows(source) == ((None, None), (None, None))
    assert source["unreadable_files"] == 1

    _write(tmp_path / "cli" / "good" / "events.jsonl", [_asked(1), _shutdown(1, 5)])
    source = _read(tmp_path)["cli"]
    assert _windows(source) == ((1, 5), (1, 5))
    assert source["unreadable_files"] == 1


def test_a_session_with_no_total_yet_is_counted_and_its_requests_unknown(tmp_path):
    _write(tmp_path / "cli" / "running" / "events.jsonl", [_asked(1)])

    source = _read(tmp_path)["cli"]

    assert _windows(source) == ((1, None), (1, None))
    assert source["sessions_without_totals"] == 1


def test_a_changed_file_is_read_again(tmp_path):
    events = tmp_path / "cli" / "live" / "events.jsonl"
    _write(events, [_asked(1)])
    assert _windows(_read(tmp_path)["cli"])[0] == (1, None)

    _write(events, [_asked(1), _shutdown(1, 7)])

    assert _windows(_read(tmp_path)["cli"])[0] == (1, 7)


def test_the_route_reads_the_copilot_home_the_cli_uses(tmp_path, monkeypatch):
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path))
    monkeypatch.setattr(copilot_usage, "vscode_storage_dir", lambda: tmp_path / "absent")

    reply = TestClient(admin_server.create_app()).get("/api/copilot/usage")

    assert reply.status_code == 200
    body = reply.json()
    assert body["read_at"] > 0
    assert [(s["id"], s["state"]) for s in body["sources"]] == [("cli", "unknown"), ("vscode", "unknown")]
    assert str(tmp_path.name) not in reply.text
