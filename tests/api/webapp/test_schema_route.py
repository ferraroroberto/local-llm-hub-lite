"""``GET /admin/api/schema``: this app's wiring of the vendored data-structure route.

The reader itself is proven in project-scaffolding; these prove which file the app
shows, that a reply holds structure only, that nothing is written beside a database,
and that the route sits behind the sub-app's bearer gate.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app_web import server as admin_server
from src.runtime_data import app_dir_env_var
from tests._webapp_token import pin_auth_token

_ROW_VALUE = "a-value-from-a-row"


@pytest.fixture
def data_dir(tmp_path, monkeypatch) -> Path:
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setenv(app_dir_env_var("local-llm-hub-lite"), str(folder))
    return folder


def _snapshot(folder: Path) -> dict:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def test_the_route_sends_the_structure_no_row_and_creates_no_file(data_dir):
    # A closed WAL database: the case where a plain read-only open writes -wal and
    # -shm beside the file.
    with closing(sqlite3.connect(data_dir / "usage.sqlite3")) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE visits (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE taps (visit_id INTEGER, control TEXT)")
        conn.execute("INSERT INTO taps VALUES (1, ?)", (_ROW_VALUE,))
        conn.commit()
    before = _snapshot(data_dir)
    assert list(before) == ["usage.sqlite3"]

    reply = TestClient(admin_server.create_app()).get("/api/schema")

    assert reply.status_code == 200 and reply.headers["cache-control"] == "no-store"
    (usage,) = reply.json()["databases"]
    assert (usage["id"], usage["label"], usage["state"]) == ("usage", "Usage log", "ok")
    assert [table["name"] for table in usage["tables"]] == ["taps", "visits"]
    assert [(link["from"], link["to"], link["kind"]) for link in usage["links"]] == [("taps", "visits", "inferred")]
    assert _ROW_VALUE not in reply.text and json.dumps(str(data_dir))[1:-1] not in reply.text
    assert _snapshot(data_dir) == before


def test_a_database_that_is_not_there_reads_unknown_and_is_not_made(data_dir):
    reply = TestClient(admin_server.create_app()).get("/api/schema")

    (usage,) = reply.json()["databases"]
    assert (usage["state"], usage["reason"], usage["tables"]) == ("unknown", "missing", None)
    assert _snapshot(data_dir) == {}


def test_a_caller_without_the_token_is_refused(data_dir):
    pin_auth_token("secret123")
    client = TestClient(admin_server.create_app())

    # A forwarded address makes the caller non-loopback.
    reply = client.get("/api/schema", headers={"X-Forwarded-For": "203.0.113.5"})

    assert reply.status_code == 401
