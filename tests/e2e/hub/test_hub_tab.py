"""End-to-end test for the Hub tab: the glance card, the Activity feed and its sheets.

The status payload and the request stream are route-intercepted, so the
figures and rows are known and no model traffic is needed.

What this locks in:
  * the glance shows the status summary's requests, errors and median, and
    names its window;
  * Activity draws one row per request, the model first and the clock last; a
    failure carries its status as a chip;
  * the filter field hides rows that lack its text; Filters & sort switches to
    Errors, badges the trigger, and Clear goes back to Requests;
  * a row opens its request sheet with the caller and the error; the By model
    and Server log rows open their sheets;
  * a quiet or outdated hub shows the empty Errors state, the startup update
    toast and the new-version banner;
  * on a wide window the glance and Activity sit side by side.
"""

from __future__ import annotations

import json
import re

from tests.e2e._surface import surface

CLOCK = re.compile(r"^\d{1,2}:\d{2}:\d{2}$")

STATUS = {
    "running": True, "pid": 4242, "port": 8020, "uptime_s": 3725.0,
    "counters": [
        {"key": "chat_model", "requests": 7, "errors": 1, "p50_ms": 640.0, "p95_ms": 2100.0,
         "in_tok": 1200, "out_tok": 800},
    ],
    "summary": {"requests": 7, "errors": 1, "p50_ms": 640.0, "since_uptime_s": 3725.0},
}

OK = {"ts": 1_791_120_001.5, "path": "/v1/messages", "model": "chat_model", "backend": "openai",
      "status": 200, "latency_ms": 640.0, "in_tok": 12, "out_tok": 30, "stop_reason": "end_turn",
      "caller": "e2e-ok-caller", "error_detail": ""}
FAILED = {"ts": 1_791_120_002.5, "path": "/v1/chat/completions", "model": "audio_model",
          "backend": "whisper", "status": 502, "latency_ms": 1500.0, "in_tok": 0, "out_tok": 0,
          "stop_reason": "", "caller": "e2e-failed-caller", "error_detail": "backend refused the connection"}


def _stub(page):
    page.route("**/admin/api/hub/status*", lambda route: route.fulfill(
        status=200, content_type="application/json", body=json.dumps(STATUS)))
    frames = "".join(f"data: {json.dumps(r)}\n\n" for r in (OK, FAILED))
    page.route("**/admin/api/hub/requests/stream*", lambda route: route.fulfill(
        status=200, content_type="text/event-stream", body=":open\nretry: 60000\n\n" + frames))


def _row_cells(page, list_id: str, marker: str) -> list:
    return page.evaluate(
        """([id, m]) => {
            const li = [...document.querySelectorAll('#' + id + ' > li')]
                .find(l => (l.textContent || '').includes(m));
            return li ? [...li.querySelectorAll('.action-row-title, .action-row-trail')]
                .map(c => (c.textContent || '').trim()) : null;
        }""",
        [list_id, marker],
    )


def test_hub_glance_activity_and_sheets(page, admin_url):
    _stub(page)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(admin_url, wait_until="load")
    page.wait_for_function("document.getElementById('hubReqCount').textContent === '7'", timeout=10000)
    assert page.inner_text("#hubErrCount") == "1"
    assert page.get_attribute("#hubErrCount", "data-tone") == "attention"
    assert page.inner_text("#hubP50") == "640 ms"
    assert page.inner_text("#hubWindow") == "since start · 1h 2m"
    surface(page, "hub.glance")

    # Activity: both rows, the model leads and the clock trails.
    page.wait_for_function(
        "document.querySelectorAll('#liveRequestsList > li').length === 2", timeout=10000)
    cells = _row_cells(page, "liveRequestsList", "e2e-ok-caller")
    assert cells[0] == "chat_model", cells
    assert CLOCK.match(cells[-1]), cells
    failed_chip = page.locator('#liveRequestsList > li:has-text("audio_model") .chip')
    assert failed_chip.inner_text() == "502"
    surface(page, "hub.activity")

    # The filter hides the rows that lack its text.
    page.fill("#liveRequestsFilter", "audio")
    assert page.locator("#liveRequestsList > li:visible").count() == 1
    page.fill("#liveRequestsFilter", "")

    # Filters & sort: Errors shows only the failure, badges the trigger; Clear undoes it.
    page.click("#activityFilterBtn")
    page.locator("#activityFilterSheet[open]").wait_for(timeout=3000)
    surface(page, "hub.filters-sheet")
    page.click('#activityScope [data-scope="errors"]')
    page.click('#activityFilterSheet [data-track="hub-filters-done"]')
    page.locator("#activityFilterSheet").wait_for(state="hidden", timeout=3000)
    assert page.is_hidden("#liveRequestsList")
    assert page.locator("#recentErrorsList > li").count() == 1
    assert page.inner_text("#activityFilterBtn .filter-badge") == "1"
    page.click("#activityFilterBtn")
    page.click("#activityFilterClear")
    page.click('#activityFilterSheet [data-track="hub-filters-done"]')
    assert page.is_visible("#liveRequestsList")
    assert page.is_hidden("#activityFilterBtn .filter-badge")

    # A row opens its request sheet with the caller and the error.
    page.locator('#liveRequestsList > li:has-text("audio_model") [data-act="request"]').click()
    sheet = page.locator("#requestSheet[open]")
    sheet.wait_for(timeout=3000)
    body = page.inner_text("#requestSheetBody")
    assert "e2e-failed-caller" in body and "backend refused the connection" in body, body
    assert page.inner_text("#requestSheetTitle") == "audio_model"
    surface(page, "hub.request-sheet")
    page.click('#requestSheet [data-close-dialog]')
    sheet.wait_for(state="hidden", timeout=3000)

    # By model: the summary and one table row per model.
    page.click("#byModelOpenBtn")
    page.locator("#byModelSheet[open]").wait_for(timeout=3000)
    assert page.inner_text("#hubByModelSummary").startswith("7 req · 14.3% err")
    assert "chat_model" in page.inner_text("#countersTable tbody")
    surface(page, "hub.by-model-sheet")
    page.click('#byModelSheet [data-close-dialog]')

    # Server log: the sheet opens with its Pause control.
    page.click("#logOpenBtn")
    page.locator("#logSheet[open]").wait_for(timeout=3000)
    surface(page, "hub.log-sheet")
    page.click("#hubLogPauseBtn")
    assert "Resume" in page.inner_text("#hubLogPauseBtn")
    page.click('#logSheet [data-close-dialog]')


def test_hub_empty_errors_and_update_prompts(page, admin_url):
    """The three surfaces that only a quiet or outdated hub shows."""
    _stub(page)
    page.route("**/admin/api/hub/requests/stream*", lambda route: route.fulfill(
        status=200, content_type="text/event-stream", body=f"data: {json.dumps(OK)}\n\n"))
    page.route("**/admin/api/restart/startup-check", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({"state": "behind", "checked_at": "e2e"})))
    page.route("**/admin/api/version", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({"git_sha": "e2e", "asset_hash": "e2e-newer-build"})))
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(admin_url, wait_until="load")

    startup = page.locator('[data-surface="app.startup-update"]')
    startup.wait_for(state="visible", timeout=10000)
    assert "Update available" in startup.inner_text()
    surface(page, "app.startup-update")
    startup.locator(".build-prompt-dismiss").click()

    # The build watch reads on the return to the foreground, not at boot.
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    banner = page.locator('[data-surface="app.update-banner"]')
    banner.wait_for(state="visible", timeout=10000)
    assert "New version available" in banner.inner_text()
    surface(page, "app.update-banner")
    banner.locator(".build-prompt-dismiss").click()

    page.click("#activityFilterBtn")
    page.click('#activityScope [data-scope="errors"]')
    page.click('#activityFilterSheet [data-track="hub-filters-done"]')
    empty = page.locator('[data-surface="hub.errors-empty"]')
    empty.wait_for(state="visible", timeout=3000)
    surface(page, "hub.errors-empty")


def test_hub_is_two_columns_on_a_wide_window(page, admin_url):
    _stub(page)
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(admin_url, wait_until="load")
    page.wait_for_selector("#activityCard", state="visible", timeout=10000)
    glance = page.locator("#hubGlance").bounding_box()
    activity = page.locator("#activityCard").bounding_box()
    assert activity["x"] > glance["x"] + glance["width"] - 1, (glance, activity)
    assert abs(activity["y"] - glance["y"]) < 2, (glance, activity)


def test_hub_sparkline_tile_is_raised_in_dark(page, admin_url):
    """The load sparkline is a raised tile in dark, never the true-black inset."""
    _stub(page)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(admin_url, wait_until="load")
    page.wait_for_selector("#hubSparklines .sparkline")
    fills = {}
    for theme in ("light", "dark"):
        page.evaluate("t => document.documentElement.setAttribute('data-theme', t)", theme)
        fills[theme] = page.evaluate(
            "[getComputedStyle(document.querySelector('#hubSparklines .sparkline')).backgroundColor,"
            " getComputedStyle(document.querySelector('#hubSparklines').closest('.card, section, article') || document.body).backgroundColor]")
    assert fills["light"][0] == "rgb(246, 248, 250)", fills
    assert fills["dark"][0] == "rgb(33, 38, 45)", fills
    assert fills["dark"][0] != fills["dark"][1], fills


def test_hub_sparkline_label_keeps_aa_contrast_on_the_tile(page, admin_url):
    _stub(page)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(admin_url, wait_until="load")
    page.wait_for_selector("#hubSparklines .sparkline-label")
    for theme in ("light", "dark"):
        page.evaluate("t => document.documentElement.setAttribute('data-theme', t)", theme)
        ratio = page.evaluate("""() => {
          const lum = c => { const [r, g, b] = c.match(/\\d+/g).slice(0, 3).map(Number)
            .map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
            return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
          const label = document.querySelector('#hubSparklines .sparkline-label');
          const a = lum(getComputedStyle(label).color);
          const b = lum(getComputedStyle(label.parentElement).backgroundColor);
          return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
        }""")
        assert ratio >= 4.5, (theme, ratio)
