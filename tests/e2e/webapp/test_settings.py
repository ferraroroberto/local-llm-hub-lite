"""The Settings page: the header gear on every tab, the theme, the worker pools and the repairs.

Text size is proven in ``test_smoke.py``, the install rows' layout in
``test_install_card.py`` and the Data structure group in ``test_data_structure.py``.
Every endpoint a phase writes to is mocked, so nothing is repaired or saved.
"""

from __future__ import annotations

import json

from playwright.sync_api import expect

from tests.e2e._settings_settled import wait_for_settings_rows
from tests.e2e._surface import surface

POOLS = {"hot-poll": 8, "user-action": 4}
ONE_MISSING = {"worst_status": "missing", "checks": [
    {"id": "venv", "label": "Virtual environment", "status": "ok", "detail": ""},
    {"id": "llama_cpp", "label": "llama.cpp binary", "status": "missing", "detail": "not found",
     "fix_id": "llama_cpp", "fix_label": "Install"},
]}
ALL_OK = {"worst_status": "ok", "checks": ONE_MISSING["checks"][:1]}


def _json(route, body, status=200):
    route.fulfill(status=status, content_type="application/json", body=json.dumps(body))


def test_the_gear_opens_settings_on_every_tab_and_the_theme_persists(page, admin_url):
    page.emulate_media(color_scheme="light")
    page.goto(admin_url, wait_until="load")
    theme = "document.documentElement.dataset.theme"
    for tab in ("Hub", "Models", "Playground"):
        page.click(f"#tab{tab}")
        page.click(f"#pane{tab} .home-settings")
        expect(page.locator("#settingsDialog")).to_be_visible()
        surface(page, "settings.dialog")
        page.click("#settingsCloseBtn")
        expect(page.locator("#settingsDialog")).to_be_hidden()

    # The header toggle is an explicit choice that survives a reload.
    page.click("#panePlayground .theme-toggle")
    page.reload(wait_until="load")
    assert page.evaluate(theme) == "dark"
    page.click("#panePlayground .home-settings")
    expect(page.locator('#themeSeg [data-theme-pref="dark"]')).to_have_attribute("aria-pressed", "true")

    # System drops it and follows the device, live.
    page.click('#themeSeg [data-theme-pref="system"]')
    assert page.evaluate("localStorage.getItem('llmhub.theme')") is None
    assert page.evaluate(theme) == "light"
    page.emulate_media(color_scheme="dark")
    page.wait_for_function(f"{theme} === 'dark'")
    expect(page.locator("#aboutPid")).not_to_have_text("—")


def test_a_worker_pool_size_is_saved_and_refused_with_its_reason(page, admin_url):
    puts = []

    def _body(sizes):
        return {"min": 1, "max": 64, "restart_pending": sizes != POOLS, "pools": [
            {"id": i, "label": i, "description": "what it runs.", "default": d, "size": sizes[i], "running": d}
            for i, d in POOLS.items()]}

    def _pools(route):
        if route.request.method != "PUT":
            return _json(route, _body(POOLS))
        sizes = json.loads(route.request.post_data)["sizes"]
        puts.append(sizes)
        if sizes["user-action"] == 13:
            return _json(route, {"detail": "user-action: size cannot be saved"}, status=400)
        return _json(route, _body({**POOLS, **sizes}))

    page.route("**/admin/api/worker-pools", _pools)
    page.goto(admin_url, wait_until="load")
    page.click("#paneHub .home-settings")
    expect(page.locator("#poolsSummary")).to_have_text("Defaults")
    page.click('#settingsDialog .settings-link[data-settings="pools"]')
    expect(page.locator("#poolsPending")).to_be_hidden()
    surface(page, "settings.pools-page")

    # Out of range is refused under the row, and nothing is sent.
    field = page.locator("#poolSize-user-action")
    field.fill("65")
    field.press("Enter")
    expect(page.locator("#poolSize-user-action-error")).to_have_text("Enter a whole number from 1 to 64")
    assert puts == []

    # A save the hub refuses puts the stored size back and says why.
    field.fill("13")
    field.press("Enter")
    expect(page.locator("#toast")).to_contain_text("size cannot be saved")
    expect(field).not_to_have_value("13")
    expect(page.locator("#poolsSummary")).to_have_text("Defaults")

    field.fill("20")
    field.press("Enter")
    expect(page.locator("#poolsSummary")).to_have_text("1 changed")
    expect(page.locator("#poolsPending")).to_be_visible()
    assert puts[-1] == {"user-action": 20}


def test_health_names_the_failing_check_and_a_failed_repair(page, admin_url):
    answer = {"body": ONE_MISSING, "status": 200}
    page.route("**/admin/api/install/status*", lambda route: _json(route, answer["body"], answer["status"]))
    page.route("**/admin/api/install/fix-all", lambda route: _json(route, {
        "ran": [{"fix_id": "llama_cpp", "ok": False, "error": "boom"}]}))
    page.goto(admin_url, wait_until="load")
    expect(page.locator("#hubHeadLine")).to_contain_text("1 install check failing")

    page.click("#paneHub .home-settings")
    expect(page.locator("#installSummary")).to_have_text("1 check failing of 2")
    page.click('#settingsDialog .settings-link[data-settings="health"]')
    wait_for_settings_rows(page)
    surface(page, "settings.health-page")
    page.click("#installFixAllBtn")
    expect(page.locator("#toast")).to_contain_text("llama_cpp (boom)")

    # A failed read is its own state, never the last answer.
    answer["status"] = 500
    page.click("#installRefreshBtn")
    expect(page.locator("#installSummary")).to_have_text("not confirmed")
    expect(page.locator("#installRows")).to_contain_text("could not be read")

    answer.update(body=ALL_OK, status=200)
    page.click("#installRefreshBtn")
    expect(page.locator("#installSummary")).to_have_text("1 check · all pass")
    expect(page.locator("#installFixAllBtn")).to_be_hidden()
