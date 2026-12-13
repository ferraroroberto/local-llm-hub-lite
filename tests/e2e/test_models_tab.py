"""End-to-end test for the Models tab: the memory glance, the rows, the menu and the detail.

The models list, the roles, the resource reading, the log tail and the Start
endpoint are route-intercepted, so the rows are known and no backend runs.

What this locks in:
  * the memory glance draws one meter per GPU and one for RAM from the
    resource reading, and a meter row opens this computer's summary with the
    running model and one not running;
  * Active lists a running and a failed backend and hides a stopped one; All
    shows it; a failed row carries its chip;
  * on a phone no row's meta line is cut off by its chip;
  * a row's one verb is Stop for a process of the hub's, failed included, and
    Start for a stopped one, which sends one request;
  * the kebab's menu names the startup policy and role in its header and
    offers Ping and Model log;
  * a row opens its sheet with the full facts and roles, and Model log shows
    the tail;
  * on a wide window the detail pane shows the first model beside the list.
"""

from __future__ import annotations

import json

from tests.e2e._surface import surface

MODELS = {"models": [
    {"id": "chat_model", "display_name": "Chat Model", "backend": "openai", "engine": "llama-server",
     "runtime_model": None, "port": 8021, "pid": 111, "controllable": True, "ownership": "ours",
     "state": "ready", "reason": "", "reachable": True, "aliases": ["agentic_light"],
     "startup": "on_demand", "idle_unload_minutes": 30, "est_vram_mb": 4096},
    {"id": "speech_model", "display_name": "Speech Model", "backend": "whisper", "engine": "whisper-server",
     "runtime_model": None, "port": 8022, "pid": None, "controllable": True, "ownership": "none",
     "state": "failed", "reason": "exited with code 1", "reachable": False, "aliases": [],
     "startup": "eager", "idle_unload_minutes": None, "est_vram_mb": 2048},
    {"id": "spare_model", "display_name": "Spare Model", "backend": "openai", "engine": "llama-server",
     "runtime_model": None, "port": 8023, "pid": None, "controllable": True, "ownership": "none",
     "state": "stopped", "reason": "", "reachable": False, "aliases": [],
     "startup": "eager", "idle_unload_minutes": None, "est_vram_mb": 1024},
]}

ROLES = {"roles": {"agentic_light": {"model_id": "chat_model", "fallback": []}}}

STATS = {
    "ram": {"used_gb": 12.0, "total_gb": 32.0, "percent": 37.5},
    "cpu": {"percent": 5.0},
    "gpus": [{"name": "NVIDIA GeForce RTX 4080", "used_mb": 14336, "total_mb": 16384,
              "vram_percent": 87.5, "util_percent": 3.0}],
    "age_s": 0.5, "history": [],
}


def _stub(page, starts):
    def json_route(body):
        return lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    def start(route):
        starts.append(route.request.method)
        route.fulfill(status=200, content_type="application/json", body="{}")

    page.route("**/admin/api/models", json_route(MODELS))
    page.route("**/admin/api/roles", json_route(ROLES))
    page.route("**/admin/api/hub/stats*", json_route(STATS))
    page.route("**/admin/api/models/chat_model/log*", json_route(
        {"id": "chat_model", "lines": ["e2e-log-line one", "e2e-log-line two"]}))
    page.route("**/admin/api/models/spare_model/start", start)


def _open_models(page, admin_url):
    page.goto(admin_url, wait_until="load")
    page.click("#tabModels")
    # The scope is remembered across tests in the shared browser context.
    page.click('#modelsScope [data-scope="active"]')
    page.wait_for_function(
        "document.querySelectorAll('#modelsList .model-row').length === 2", timeout=10000)


def test_models_memory_rows_menu_and_sheet(page, admin_url):
    starts = []
    _stub(page, starts)
    page.set_viewport_size({"width": 390, "height": 844})
    _open_models(page, admin_url)

    # Memory: one GPU meter (attention past 75%) and RAM.
    page.wait_for_function(
        "document.querySelectorAll('#modelsMemoryList .memory-meter:not(.is-unknown)').length === 2",
        timeout=10000)
    gpu = page.locator("#modelsMemoryList .memory-row").first
    assert "RTX 4080" in gpu.inner_text()
    assert gpu.locator(".memory-meter").get_attribute("data-level") == "warn"
    assert page.locator("#modelsMemoryNote").is_hidden()
    surface(page, "models.memory-glance")

    # Active hides the stopped row; the failed row carries its chip.
    rows = page.locator("#modelsList .model-row")
    assert "Spare Model" not in page.inner_text("#modelsList")
    speech = page.locator('#modelsList .model-row[data-id="speech_model"]')
    assert speech.locator('.chip[data-tone="danger"]').inner_text() == "failed"
    page.click('#modelsScope [data-scope="all"]')
    page.wait_for_function(
        "document.querySelectorAll('#modelsList .model-row').length === 3", timeout=5000)
    assert rows.count() == 3

    # On a phone a row's chip never cuts its meta line: the kind, port and
    # footprint stay whole, the chip moving to a second line when it must.
    cut = page.eval_on_selector_all(
        "#modelsList .action-row-meta-text",
        "els => els.filter(e => e.scrollWidth > e.clientWidth).map(e => e.textContent)")
    assert not cut, f"row meta cut off at 390px: {cut}"

    # One verb: Stop on a process of the hub's (running, or failed and maybe
    # hung), Start on a stopped one, which sends one request.
    chat = page.locator('#modelsList .model-row[data-id="chat_model"]')
    assert chat.locator('.action-row-verb').get_attribute("data-act") == "stop"
    assert speech.locator('.action-row-verb').get_attribute("data-act") == "stop"
    page.locator('#modelsList .model-row[data-id="spare_model"] .action-row-verb[data-act="start"]').click()
    page.wait_for_timeout(300)
    assert starts == ["POST"]
    page.click('#modelsScope [data-scope="active"]')
    page.wait_for_function(
        "document.querySelectorAll('#modelsList .model-row').length === 2", timeout=5000)
    surface(page, "models.list")

    # The kebab's menu: startup policy and role in the header, Ping and Model log.
    chat.locator(".row-kebab").click()
    menu = page.locator('[data-surface="models.row-menu"]')
    menu.wait_for(state="visible", timeout=5000)
    head = menu.inner_text()
    assert "on demand · loaded" in head and "Agentic Light" in head, head
    assert menu.locator('[data-act="ping"]').is_enabled()
    surface(page, "models.row-menu")
    page.keyboard.press("Escape")

    # The row opens its sheet: the facts, the role, then the log tail.
    chat.locator(".action-row-main").click()
    sheet = page.locator("#modelSheet")
    sheet.wait_for(state="visible", timeout=5000)
    assert page.inner_text("#modelSheetTitle") == "Chat Model"
    body = page.inner_text("#modelSheetBody")
    assert "agentic_light" in body and "~4.0 GB" in body and "Agentic Light" in body, body
    page.click('#modelSheetBody [data-act="log"]')
    page.wait_for_function(
        "(document.querySelector('#modelSheetBody .model-log-tail') || {}).textContent"
        " && document.querySelector('#modelSheetBody .model-log-tail').textContent.includes('e2e-log-line two')",
        timeout=5000)
    surface(page, "models.model-sheet")
    page.click("#modelSheetCloseBtn")
    sheet.wait_for(state="hidden", timeout=5000)

    # A meter row opens this computer's summary: running now, and can start.
    gpu.locator(".action-row-main").click()
    sheet.wait_for(state="visible", timeout=5000)
    assert page.inner_text("#modelSheetTitle") == "This computer"
    summary = page.inner_text("#modelSheetBody")
    assert "Chat Model" in summary and "Spare Model" in summary, summary
    surface(page, "models.host-summary")
    page.click("#modelSheetCloseBtn")


def test_models_wide_detail_pane(page, admin_url):
    _stub(page, [])
    page.set_viewport_size({"width": 1280, "height": 900})
    _open_models(page, admin_url)
    pane = page.locator("#modelsDetail")
    pane.wait_for(state="visible", timeout=5000)
    page.wait_for_function(
        "(document.querySelector('#modelsDetail .wide-detail-head h2') || {}).textContent === 'Chat Model'",
        timeout=5000)
    assert page.locator('#modelsList .model-row[data-id="chat_model"]').get_attribute("class").find("is-selected") != -1
    page.locator('#modelsList .model-row[data-id="speech_model"] .action-row-main').click()
    page.wait_for_function(
        "document.querySelector('#modelsDetail .wide-detail-head h2').textContent === 'Speech Model'",
        timeout=5000)
    assert "exited with code 1" in pane.inner_text()
    assert page.locator("#modelSheet").is_hidden()
    surface(page, "models.detail-pane")
