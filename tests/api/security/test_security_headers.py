"""The frame, nosniff and referrer headers reach every response the hub and its admin app send."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from app_web import server as admin_server
from src import server as server_mod
from src.http.security_headers import SECURITY_HEADERS, SecurityHeadersMiddleware
from tests._webapp_token import pin_auth_token

_EXPECTED = {name.decode(): value.decode() for name, value in SECURITY_HEADERS.items()}


def _assert_secured(response) -> None:
    for name, value in _EXPECTED.items():
        assert response.headers.get(name) == value, name


def test_hub_responses_carry_the_headers():
    pin_auth_token("")
    client = TestClient(server_mod.app)
    _assert_secured(client.get("/health"))
    _assert_secured(client.get("/v1/models"))


def test_hub_refusals_carry_the_headers():
    pin_auth_token("secret123")
    r = TestClient(server_mod.app).get("/v1/models", headers={"X-Forwarded-For": "203.0.113.5"})
    assert r.status_code == 401
    _assert_secured(r)


def test_admin_app_responses_carry_the_headers():
    pin_auth_token("")
    _assert_secured(TestClient(admin_server.create_app()).get("/api/healthz"))


def test_a_header_the_route_set_is_not_overridden():
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/framed")
    def framed():
        return PlainTextResponse("ok", headers={"X-Frame-Options": "SAMEORIGIN"})

    r = TestClient(app).get("/framed")
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
    assert r.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("name", sorted(_EXPECTED))
def test_each_header_is_named_once(name):
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/")
    def index():
        return PlainTextResponse("ok")

    assert len(TestClient(app).get("/").headers.get_list(name)) == 1
