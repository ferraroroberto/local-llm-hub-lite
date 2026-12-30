"""The issue claims and gate markers behind a lane's labels, and the limits' config block."""

from __future__ import annotations

import json

import pytest

from src import host_profile
from src.health.lane_labels import GateMarker, LaneLabels, state_dirs


def _write(path, body) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")


def _claim(session, repo, number, started_at) -> dict:
    return {"owner_session_id": session, "repo": repo, "number": number, "started_at": started_at}


def test_the_newest_claim_of_a_session_wins_across_folders(tmp_path):
    _write(tmp_path / "a" / "active-issues.json", {
        "app#1": _claim("s1", "app", 1, "2030-01-01T00:00:00Z"), "app#2": _claim(None, "app", 2, "2030-01-01T00:00:00Z")})
    _write(tmp_path / "b" / "active-issues.json", {"lib#3": _claim("s1", "lib", 3, "2030-01-02T00:00:00Z")})

    assert LaneLabels([tmp_path / "a", tmp_path / "b"]).issues() == {"s1": ("lib", 3)}


@pytest.mark.parametrize("body", ["{not json", "[1, 2]", '{"x": 5}'])
def test_damaged_claims_name_no_issue(tmp_path, body):
    _write(tmp_path / "active-issues.json", body)

    assert LaneLabels([tmp_path]).issues() == {}


def test_a_gate_marker_is_read_and_follows_its_file(tmp_path):
    marker = tmp_path / "gate-inflight" / "42.json"
    labels = LaneLabels([tmp_path])
    assert labels.gates() == []

    _write(marker, {"pid": 42, "label": "gate", "started": "1970-01-01T00:01:40Z"})
    assert labels.gates() == [GateMarker(42, 100.0, "gate", None)]
    _write(marker, {"pid": 42, "label": "gate", "started": "1970-01-01T00:01:40Z", "stage": "browser"})
    assert labels.gates() == [GateMarker(42, 100.0, "gate", "browser")]
    marker.unlink()
    assert labels.gates() == []


def test_gates_that_cannot_be_told_are_unknown(tmp_path):
    assert LaneLabels([]).gates() is None
    _write(tmp_path / "gate-inflight" / "42.json", "{half a")
    assert LaneLabels([tmp_path]).gates() is None


def test_the_state_folders_follow_their_variables(tmp_path, monkeypatch):
    for name in ("lite", "claude"):
        (tmp_path / name).mkdir()
    monkeypatch.setenv("COPILOT_HOOKS_STATE_DIR", str(tmp_path / "lite"))
    monkeypatch.setenv("CLAUDE_HOOKS_STATE_DIR", str(tmp_path / "claude"))
    assert state_dirs() == [tmp_path / "lite", tmp_path / "claude"]

    monkeypatch.delenv("COPILOT_HOOKS_STATE_DIR")
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / "home"))
    (tmp_path / "home" / "app-launcher-lite-state").mkdir(parents=True)
    assert state_dirs() == [tmp_path / "home" / "app-launcher-lite-state", tmp_path / "claude"]


@pytest.mark.parametrize(("block", "expected"), [
    (None, (25.0, 30.0)), ({"heavy_percent": 40}, (40.0, 30.0)), ({"heavy_sustain_s": 10}, (25.0, 10.0))])
def test_the_limits_come_from_the_config_block(block, expected, monkeypatch):
    monkeypatch.setattr(host_profile, "_load_config", lambda: {"lane_load": block})
    limits = host_profile.lane_load_limits()

    assert (limits.heavy_percent, limits.heavy_sustain_s) == expected


@pytest.mark.parametrize("value", [0, -1, 101, True, "25"])
def test_an_unusable_limit_is_refused(value, monkeypatch):
    monkeypatch.setattr(host_profile, "_load_config", lambda: {"lane_load": {"heavy_percent": value}})

    with pytest.raises(ValueError, match="heavy_percent"):
        host_profile.lane_load_limits()
