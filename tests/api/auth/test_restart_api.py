"""The build readout's restart route is mounted on the /admin sub-app behind the bearer gate.

``src/self_restart.py`` is vendored verbatim and tested in project-scaffolding; this covers the
app-side wiring. No test posts a same-origin restart through the real app, because that would run
the real ``tray.bat --restart``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app_web import server as admin_server
from src.http.auth_middleware import require_authenticated
from src.self_restart import TRAY_RESTART, RestartTarget, restart_router
from tests._webapp_token import pin_auth_token

_PROXY_HEADERS = {"X-Forwarded-For": "203.0.113.5"}  # forces is_loopback=False
TOKEN = "secret123"
ORIGIN = {"Origin": "http://testserver"}
ROOT = Path(__file__).resolve().parents[3]


def _admin_client() -> TestClient:
    pin_auth_token(TOKEN)
    return TestClient(admin_server.create_app())


def test_the_app_declares_the_tray_recipe_as_its_only_target():
    res = _admin_client().get("/api/restart")  # loopback: no token needed
    assert res.status_code == 200
    assert [t["id"] for t in res.json()["targets"]] == ["app"]


def test_a_remote_caller_without_the_token_cannot_read_or_start_a_restart():
    client = _admin_client()
    assert client.get("/api/restart", headers=_PROXY_HEADERS).status_code == 401
    res = client.post("/api/restart", json={"target": "app"}, headers={**_PROXY_HEADERS, **ORIGIN})
    assert res.status_code == 401


def test_a_cross_origin_post_is_refused_even_with_the_token():
    res = _admin_client().post(
        "/api/restart", json={"target": "app"},
        headers={**_PROXY_HEADERS, "Authorization": f"Bearer {TOKEN}", "Origin": "https://elsewhere.example"},
    )
    assert res.status_code == 403


def test_the_route_refuses_when_the_middleware_is_missing(tmp_path: Path):
    bare = FastAPI()
    bare.include_router(restart_router(
        targets=[RestartTarget("app", "Restart app", TRAY_RESTART)],
        status_dir=tmp_path / "restart", guard=require_authenticated, root=tmp_path,
        spawn=lambda spec, root: pytest.fail("a restart started without auth"),
    ))
    res = TestClient(bare).post("/api/restart", json={"target": "app"}, headers=ORIGIN)
    assert res.status_code == 401


def test_the_recipe_runs_the_repos_own_tray_bat():
    assert TRAY_RESTART[-2:] == (".\\tray.bat", "--restart")
    assert (ROOT / "tray.bat").is_file()


def test_the_sheets_update_endpoints_are_wired_to_routes_the_admin_app_serves():
    # The sheet defaults to /api/restart/{check,pull}; the SPA is mounted under /admin, so
    # main.js must pass the prefixed paths or Check/Pull miss with a 404.
    main_js = (ROOT / "app_web" / "static" / "main.js").read_text(encoding="utf-8")
    client = _admin_client()
    headers = {"Origin": "https://elsewhere.example", "Authorization": f"Bearer {TOKEN}"}
    for option, route in (("checkEndpoint", "/api/restart/check"), ("pullEndpoint", "/api/restart/pull")):
        assert f"{option}: '/admin{route}'" in main_js
        # A cross-origin POST is refused (403) before any git runs; a 404 would mean no such route.
        assert client.post(route, headers=headers).status_code == 403


def test_the_startup_update_toast_and_setting_are_wired_to_routes_the_admin_app_serves():
    # Both the toast and the Settings row default to /api/restart/...; under /admin they must
    # name the prefixed paths or the startup check and the setting miss with a 404.
    static = ROOT / "app_web" / "static"
    main_js = (static / "main.js").read_text(encoding="utf-8")
    settings_js = (static / "settings" / "settings.js").read_text(encoding="utf-8")
    assert "startupEndpoint: '/admin/api/restart/startup-check'" in main_js
    assert "endpoint: '/admin/api/restart/auto-update'" in settings_js
    client = _admin_client()
    # A router whose startup handler never ran (no lifespan here) reads not-started, never in sync.
    startup = client.get("/api/restart/startup-check")
    assert startup.status_code == 200
    assert startup.json()["state"] == "not-started"
    assert client.get("/api/restart/auto-update").status_code == 200
    # Both routes sit behind the bearer gate for a remote caller.
    for route in ("/api/restart/startup-check", "/api/restart/auto-update"):
        assert client.get(route, headers=_PROXY_HEADERS).status_code == 401
    cross_origin = {**_PROXY_HEADERS, "Authorization": f"Bearer {TOKEN}", "Origin": "https://elsewhere.example"}
    assert client.post("/api/restart/auto-update", json={"enabled": True}, headers=cross_origin).status_code == 403
