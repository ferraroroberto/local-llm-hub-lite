"""Settings › Security sets the sign-in password, and the login route accepts it.

``src/security_routes.py`` is vendored and tested in project-scaffolding; this covers the
app-side wiring: the guard, the shared hash file, the access token a first password brings
and that ``restart_needed`` is never claimed.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app_web import server as admin_server
from src import password as app_password
from src.http.webapp_config import (
    WebappConfig,
    current_auth_token,
    load_webapp_config,
    save_webapp_config,
    store_auth_token,
)
from tests._webapp_token import pin_auth_token

REMOTE = {"X-Forwarded-For": "203.0.113.5"}  # forces is_loopback=False
NEW_PASSWORD = "correct horse battery"
ROUTE = "/api/security/password"


@pytest.fixture(autouse=True)
def _own_password_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(app_password.ENV_VAR, str(tmp_path / "app_password.json"))


def _client() -> TestClient:
    return TestClient(admin_server.create_app())


def test_a_password_set_here_signs_another_device_in_without_a_restart(caplog) -> None:
    client = _client()
    assert client.get(ROUTE).json() == {"configured": False}
    with caplog.at_level(logging.DEBUG):
        saved = client.post(ROUTE, json={"password": NEW_PASSWORD})
        wrong = client.post("/api/login", json={"password": "nope"}, headers=REMOTE)
        login = client.post("/api/login", json={"password": NEW_PASSWORD}, headers=REMOTE)

    assert saved.status_code == 200
    assert saved.json() == {"restart_needed": False, "access_token_created": True}
    assert client.get(ROUTE).json() == {"configured": True}
    assert wrong.status_code == 401
    assert login.status_code == 200
    token = login.json()["token"]
    assert token and token == current_auth_token()
    bearer = {**REMOTE, "Authorization": f"Bearer {token}"}
    assert client.get(ROUTE, headers=bearer).status_code == 200
    assert NEW_PASSWORD not in caplog.text and token not in caplog.text


def test_a_remote_caller_without_the_token_can_neither_read_nor_set_it() -> None:
    pin_auth_token("secret123")
    client = _client()
    assert client.get(ROUTE, headers=REMOTE).status_code == 401
    assert client.post(ROUTE, json={"password": NEW_PASSWORD}, headers=REMOTE).status_code == 401
    assert not app_password.is_configured()


def test_an_existing_access_token_is_kept() -> None:
    pin_auth_token("secret123")
    saved = _client().post(ROUTE, json={"password": NEW_PASSWORD})
    assert saved.json()["access_token_created"] is False
    assert current_auth_token() == "secret123"


def test_the_terminal_setter_and_the_old_plaintext_value_both_read_as_set() -> None:
    save_webapp_config(WebappConfig(auth_password="legacy"))
    assert _client().get(ROUTE).json() == {"configured": True}

    save_webapp_config(WebappConfig())
    app_password.set_password(NEW_PASSWORD)  # what `python -m src.password set` calls
    assert _client().get(ROUTE).json() == {"configured": True}


def test_storing_the_token_keeps_the_other_settings() -> None:
    save_webapp_config(WebappConfig(auth_password="legacy", extra_allowlist=["198.51.100.0/24"]))
    store_auth_token("fresh-token")
    cfg = load_webapp_config()
    assert (cfg.auth_token, cfg.auth_password, cfg.extra_allowlist) == (
        "fresh-token", "legacy", ["198.51.100.0/24"],
    )
