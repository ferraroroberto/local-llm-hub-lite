"""Unit tests for src/http/auth_middleware.py's shared ``_authenticate`` helper
(issue #195): BearerTokenMiddleware (the /admin sub-app) and
ParentBearerTokenMiddleware (the parent hub app) both delegate to it now
instead of each carrying its own near-identical dispatch body. These tests
exercise the actual token-configured + non-loopback path, which had no
direct coverage before (indirect coverage only, via other endpoint tests
that all ran token-less/loopback).
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app_web import server as admin_server
from src import server as server_mod
from tests._webapp_token import pin_auth_token

_PROXY_HEADERS = {"X-Forwarded-For": "203.0.113.5"}  # forces is_loopback=False


def _admin_client(token: str) -> TestClient:
    pin_auth_token(token)
    return TestClient(admin_server.create_app())


def test_admin_blocks_non_loopback_without_token():
    client = _admin_client("secret123")
    r = client.get("/api/hub/status", headers=_PROXY_HEADERS)
    assert r.status_code == 401
    assert "WWW-Authenticate" in r.headers


def test_admin_allows_non_loopback_with_correct_token():
    client = _admin_client("secret123")
    r = client.get(
        "/api/hub/status",
        headers={**_PROXY_HEADERS, "Authorization": "Bearer secret123"},
    )
    assert r.status_code == 200


def test_admin_blocks_non_loopback_with_wrong_token():
    client = _admin_client("secret123")
    r = client.get(
        "/api/hub/status",
        headers={**_PROXY_HEADERS, "Authorization": "Bearer nope"},
    )
    assert r.status_code == 401


def test_admin_exempt_path_bypasses_even_without_token():
    client = _admin_client("secret123")
    r = client.get("/api/healthz", headers=_PROXY_HEADERS)
    assert r.status_code == 200


def test_admin_loopback_bypasses_without_token():
    client = _admin_client("secret123")
    r = client.get("/api/hub/status")  # no proxy headers -> loopback
    assert r.status_code == 200


def _patch_parent_token(monkeypatch, token: str) -> None:
    pin_auth_token(token)


def test_parent_blocks_non_loopback_without_token(monkeypatch):
    _patch_parent_token(monkeypatch, "parentsecret")
    client = TestClient(server_mod.app)
    r = client.get("/v1/models", headers=_PROXY_HEADERS)
    assert r.status_code == 401


def test_parent_allows_non_loopback_with_correct_token(monkeypatch):
    _patch_parent_token(monkeypatch, "parentsecret")
    client = TestClient(server_mod.app)
    r = client.get(
        "/v1/models",
        headers={**_PROXY_HEADERS, "Authorization": "Bearer parentsecret"},
    )
    assert r.status_code == 200


def test_parent_allows_non_loopback_with_correct_api_key(monkeypatch):
    """``x-api-key`` is an equal alternative to the bearer token (#461) — an
    Anthropic SDK configured the ordinary way authenticates without any
    ``default_headers`` special-casing."""
    _patch_parent_token(monkeypatch, "parentsecret")
    client = TestClient(server_mod.app)
    r = client.get(
        "/v1/models",
        headers={**_PROXY_HEADERS, "x-api-key": "parentsecret"},
    )
    assert r.status_code == 200


def test_parent_blocks_non_loopback_with_wrong_api_key(monkeypatch):
    _patch_parent_token(monkeypatch, "parentsecret")
    client = TestClient(server_mod.app)
    r = client.get("/v1/models", headers={**_PROXY_HEADERS, "x-api-key": "nope"})
    assert r.status_code == 401


def test_parent_loopback_still_bypasses_with_junk_api_key(monkeypatch):
    """Loopback bypass is unchanged — an SDK's default ``api_key="local-dummy"``
    must not start failing locally now that the header is read."""
    _patch_parent_token(monkeypatch, "parentsecret")
    client = TestClient(server_mod.app)
    r = client.get("/v1/models", headers={"x-api-key": "local-dummy"})
    assert r.status_code == 200


def test_parent_exempt_path_bypasses_even_without_token(monkeypatch):
    _patch_parent_token(monkeypatch, "parentsecret")
    client = TestClient(server_mod.app)
    r = client.get("/health", headers=_PROXY_HEADERS)
    assert r.status_code == 200


def test_parent_healthz_is_open_and_version_stays_gated(monkeypatch):
    """The vendored health routes: /healthz answers any caller, /api/version
    keeps the parent gate (loopback bypasses) and serves the build identity."""
    _patch_parent_token(monkeypatch, "parentsecret")
    client = TestClient(server_mod.app)
    r = client.get("/healthz", headers=_PROXY_HEADERS)
    assert r.status_code == 200
    assert r.json() == {"ok": True, "service": "local-llm-hub-lite"}
    assert client.get("/api/version", headers=_PROXY_HEADERS).status_code == 401
    r = client.get("/api/version")
    assert r.status_code == 200
    assert set(r.json()) == {"git_sha", "built_at"}
    assert client.get("/health", headers=_PROXY_HEADERS).status_code == 200


def test_admin_refuses_a_token_in_the_url_query():
    client = _admin_client("secret123")
    r = client.get("/api/hub/status?token=secret123", headers=_PROXY_HEADERS)
    assert r.status_code == 401


def test_parent_refuses_a_token_in_the_url_query(monkeypatch):
    _patch_parent_token(monkeypatch, "parentsecret")
    client = TestClient(server_mod.app)
    r = client.get("/v1/models?token=parentsecret", headers=_PROXY_HEADERS)
    assert r.status_code == 401


def test_lan_link_carries_the_token_in_the_fragment_not_the_query():
    from src.http.webapp_config import append_auth_token

    url = append_auth_token("http://192.0.2.7:8020/admin/?tab=hub", "abc")
    assert url == "http://192.0.2.7:8020/admin/?tab=hub#token=abc"
    assert append_auth_token("http://192.0.2.7:8020/admin/", "") == "http://192.0.2.7:8020/admin/"
