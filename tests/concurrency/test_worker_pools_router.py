"""GET/PUT /admin/api/worker-pools: the Settings › Worker pools sheet's backend."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app_web.routers import worker_pools
from src import server as server_mod
from src.concurrency import pool_sizes
from tests._webapp_token import pin_auth_token

URL = "/admin/api/worker-pools"


@pytest.fixture
def saved_file(tmp_path, monkeypatch):
    """The saved file, absent; the running sizes are pinned so this PC's own saved sizes never show."""
    path = tmp_path / "worker_pools.json"
    monkeypatch.setattr(pool_sizes, "DEFAULT_PATH", path)
    monkeypatch.setattr(worker_pools, "RUNNING_SIZES", dict(pool_sizes.DEFAULTS))
    return path


@pytest.fixture
def client(saved_file):
    return TestClient(server_mod.app)


def test_get_lists_the_five_pools_with_defaults(client):
    body = client.get(URL).json()
    assert [p["id"] for p in body["pools"]] == ["hot-poll", "heavy-read", "user-action", "backend-lifecycle", "backend-ready"]
    assert all(p["description"] and p["size"] == p["running"] == p["default"] for p in body["pools"])
    assert (body["min"], body["max"]) == (1, 64)
    assert body["restart_pending"] is False


def test_put_saves_and_reports_a_pending_restart(client, saved_file):
    r = client.put(URL, json={"sizes": {"user-action": 20}})
    assert r.status_code == 200, r.text
    body = r.json()
    row = {p["id"]: p for p in body["pools"]}["user-action"]
    assert (row["size"], row["running"]) == (20, 4)
    assert body["restart_pending"] is True
    assert json.loads(saved_file.read_text(encoding="utf-8")) == {"user-action": 20}


@pytest.mark.parametrize("size", [0, 65, "many", None])
def test_put_refuses_a_bad_size_with_the_reason(client, saved_file, size):
    r = client.put(URL, json={"sizes": {"user-action": size}})
    assert r.status_code == 400
    assert r.json()["detail"].startswith("user-action: size must be")
    assert not saved_file.exists()


def test_put_refuses_a_body_without_sizes(client):
    assert client.put(URL, json={}).status_code == 400


def test_a_caller_without_the_token_is_refused(client, saved_file):
    pin_auth_token("secret123")
    # A forwarded address makes the caller non-loopback.
    r = client.put(URL, json={"sizes": {"user-action": 9}}, headers={"X-Forwarded-For": "203.0.113.5"})
    assert r.status_code == 401
    assert not saved_file.exists()
