"""End-to-end checks of the vendored sign-in sheet on the /admin SPA.

The e2e hub is loopback, so it never asks for a password. These tests put a
stand-in auth layer in front of the SPA with Playwright routes (every
``/admin/api/*`` call answers 401 until it carries the good bearer token;
``/admin/api/login`` checks the password) and prove the two flows:

  * a wrong password keeps the sheet open and says so, then a correct
    password closes the sheet and stores the token under the app's
    existing ``llmhub.token`` key;
  * a device that already holds a token never sees the sheet.

A last check sets a password in Settings against the real hub and signs in with it.
The hub's password file is the throwaway one ``tests/conftest.py`` names.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import Page, Route, expect

from src import password as app_password
from tests.e2e._surface import surface

pytestmark = pytest.mark.usefixtures("admin_url")

TOKEN_KEY = "llmhub.token"
GOOD_TOKEN = "e2e-good-token"
GOOD_PASSWORD = "e2e-right-password"


def _install_auth_layer(page: Page) -> None:
    def _api(route: Route) -> None:
        if route.request.url.endswith("/admin/api/login"):
            body = json.loads(route.request.post_data or "{}")
            if body.get("password") == GOOD_PASSWORD:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"token": GOOD_TOKEN}))
            else:
                route.fulfill(status=401, content_type="application/json",
                              body=json.dumps({"detail": "bad password"}))
            return
        if route.request.headers.get("authorization") == f"Bearer {GOOD_TOKEN}":
            route.continue_()
            return
        route.fulfill(status=401, content_type="application/json",
                      body=json.dumps({"detail": "auth required"}))

    page.route("**/admin/api/**", _api)


def test_wrong_password_then_correct_password_signs_in(page: Page, admin_url: str) -> None:
    _install_auth_layer(page)
    page.goto(admin_url)
    sheet = page.locator("dialog.sign-in")
    expect(sheet).to_be_visible()
    surface(page, "shared.login")
    page.locator("dialog.sign-in input[type=password]").fill("nope")
    page.locator("dialog.sign-in [data-track=sign-in-submit]").click()
    expect(page.locator("dialog.sign-in [role=alert]")).to_have_text("Wrong password")
    expect(sheet).to_be_visible()
    assert page.evaluate(f"localStorage.getItem('{TOKEN_KEY}')") is None

    page.locator("dialog.sign-in input[type=password]").fill(GOOD_PASSWORD)
    page.locator("dialog.sign-in [data-track=sign-in-submit]").click()
    expect(sheet).not_to_be_visible()
    assert page.evaluate(f"localStorage.getItem('{TOKEN_KEY}')") == GOOD_TOKEN

    # A device that already holds the token never sees the sheet.
    page.reload()
    expect(page.locator("#buildReadout")).not_to_be_empty()
    expect(page.locator("dialog.sign-in[open]")).to_have_count(0)
    assert page.evaluate(f"localStorage.getItem('{TOKEN_KEY}')") == GOOD_TOKEN


def test_a_password_set_in_settings_signs_in(page: Page, admin_url: str) -> None:
    # The save below writes the hub's password file: never the live one.
    password_file = Path(os.environ[app_password.ENV_VAR])
    assert password_file.resolve() != app_password.DEFAULT_PATH.resolve()
    new_password = "e2e-new-password"

    # Never answered: the install checks take seconds on a busy machine, and nothing here may wait on them.
    page.add_init_script("""const live = window.fetch;
        window.fetch = (url, opts) => String(url).includes('/api/install/status') ? new Promise(() => {}) : live(url, opts);""")
    page.goto(admin_url)
    page.click("#paneHub .home-settings")
    row = page.locator("#securityPasswordRow")
    state = row.locator("[data-security-password-state]")
    expect(state).to_have_text(re.compile("^(Set|Not set)$"))
    surface(page, "shared.security")

    row.click()
    sheet = page.locator("dialog.security-password")
    new_field = sheet.locator(".security-password-new")
    confirm = sheet.locator(".security-password-confirm")
    save = sheet.locator(".security-password-save")
    surface(page, "shared.set-password")
    new_field.fill(new_password)
    confirm.fill("something else")
    save.click()
    expect(sheet.locator("[role=alert]")).to_have_text("The two passwords differ")
    confirm.fill(new_password)
    save.click()
    expect(sheet.locator(".security-password-title")).to_have_text("Password saved")
    expect(sheet.locator(".security-password-hint")).to_contain_text("Sign-ins use the new password from now on.")
    expect(sheet.locator(".security-password-restart")).to_be_hidden()
    expect(state).to_have_text("Set")
    sheet.locator(".security-password-done").click()

    # Restart now shows only when the route asks for a restart, and opens the app's own sheet.
    page.route(
        "**/admin/api/security/password",
        lambda route: route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps({"restart_needed": True, "access_token_created": False}),
        ),
    )
    row.click()
    new_field.fill(new_password)
    confirm.fill(new_password)
    save.click()
    sheet.locator(".security-password-restart").click()
    expect(page.locator("dialog.restart-sheet")).to_be_visible()
    page.unroute("**/admin/api/security/password")

    # Sign in with it: every admin call without a token is refused, the login reaches the hub.
    def _locked(route: Route) -> None:
        request = route.request
        if request.url.endswith("/admin/api/login") or request.headers.get("authorization"):
            route.continue_()
            return
        route.fulfill(status=401, content_type="application/json", body=json.dumps({"detail": "auth required"}))

    page.route("**/admin/api/**", _locked)
    page.reload()
    sign_in = page.locator("dialog.sign-in")
    sign_in.locator("input[type=password]").fill("not-it")
    sign_in.locator("[data-track=sign-in-submit]").click()
    expect(sign_in.locator("[role=alert]")).to_have_text("Wrong password")
    sign_in.locator("input[type=password]").fill(new_password)
    sign_in.locator("[data-track=sign-in-submit]").click()
    expect(sign_in).not_to_be_visible()
    assert page.evaluate(f"Boolean(localStorage.getItem('{TOKEN_KEY}'))")
    password_file.unlink()
