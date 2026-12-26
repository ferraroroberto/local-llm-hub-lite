"""End-to-end test for Machine health on the Hub tab and Settings › Startup.

Both reads are route-intercepted, and the Startup save is mocked, so the
verdict is known and no config file is written.

What this locks in:
  * an act verdict tones the Machine health row and reaches the header line;
  * the row opens its sheet: verdict, suggested fix, ports, the exhaustion
    event, free space per drive and each alert with how it was delivered;
  * Models at startup lists one switch per model, a flip PATCHes that one
    model and moves the switch only once the save confirms, and a refused
    save puts it back;
  * the sheet fits a phone in light and dark and a wide window;
  * the header line's health part is whole on a phone, and says nothing while
    the only unknown is a probe still warming after a start;
  * an open modal dims the whole window, the reserved scrollbar gutter included.
"""

from __future__ import annotations

import io
import json

from PIL import Image
from playwright.sync_api import expect

from tests.e2e._settings_settled import wait_for_settings_rows
from tests.e2e._surface import surface

NOW = 1_797_096_100.0
HEALTH = {
    "host_id": "this-pc", "verdict": "act", "reason": "TCP ran out of ephemeral ports 1 min ago (+1 more)",
    "fix": "No reboot: ports drain in minutes once the burst stops; find the process holding the most ports",
    "findings": [
        {"level": "act", "kind": "system", "metric": "tcp_exhaustion", "value": 1, "process": None,
         "reason": "TCP ran out of ephemeral ports 1 min ago", "fix": "No reboot"},
        {"level": "watch", "kind": "disk", "metric": "disk_free", "value": 12.0, "process": None,
         "reason": "E: has 120 GB free (12%)", "fix": "Free space"},
    ],
    "offenders": {"ports": []}, "system": {}, "coverage": {}, "sampled_at": NOW, "sample_ms": 40.0,
    "ports": {"sampled_at": NOW, "sample_ms": 40.0, "cpu_ms": 10.0, "interval_s": 30.0, "samples": 4,
              "stale": False, "coverage": {"tcp": "ok", "udp": "ok"},
              "tcp": {"used": 15800, "total": 16384, "percent": 96.4, "range": [49152, 65535], "time_wait": 9000},
              "udp": {"used": 20, "total": 16384, "percent": 0.1, "range": [49152, 65535]},
              "top_holders": [{"name": "client.exe", "pid": 77, "value": 15000, "tcp": 15000, "udp": 0,
                               "rate_per_hour": None}]},
    "disks": [],
    "drives": [{"drive": "C:", "free_gb": 800.0, "total_gb": 1800.0, "free_percent": 44.4},
               {"drive": "E:", "free_gb": 120.0, "total_gb": 1000.0, "free_percent": 12.0}],
    "port_events": [{"record_id": 9, "ts": NOW - 60, "event_id": 4231, "protocol": "tcp",
                     "reason": "TCP ran out of ephemeral ports"}],
    "enabled": True, "interval_s": 30.0, "samples": 4,
    "alerts": [{"ts": NOW - 30, "kind": "act", "reason": "TCP ran out of ephemeral ports 1 min ago",
                "fix": "No reboot", "delivery": "unconfigured",
                "delivery_note": "no Telegram bot token and chat id in config/webapp_config.json"}],
}
STARTUP = {"models": [{"id": "qwen", "name": "qwen3.5-4b", "engine": "llama-server", "with_hub": True},
                      {"id": "whisp", "name": "whisper", "engine": "whisper-server", "with_hub": True}]}


def _json(route, body, status=200):
    route.fulfill(status=status, content_type="application/json", body=json.dumps(body))


def _assert_health_part_whole(page):
    """The header line's first part ends inside the line, clear of any ellipsis."""
    spare = page.evaluate(
        "() => { const line = document.getElementById('hubHeadLine');"
        " const part = line.querySelector('.head-part').getBoundingClientRect();"
        " const ellipsis = line.scrollWidth > line.clientWidth ? 16 : 0;"
        " return line.getBoundingClientRect().right - ellipsis - part.right; }")
    assert spare >= -0.5, f"the health part is clipped by {-spare:.1f} px"


def _assert_window_dimmed_to_the_edge(page):
    """A pixel in the right-hand gutter matches one inside the backdrop."""
    size = page.viewport_size
    shot = Image.open(io.BytesIO(page.screenshot(animations="disabled"))).convert("RGB")
    y = size["height"] - 8
    edge, inside = shot.getpixel((size["width"] - 3, y)), shot.getpixel((size["width"] - 40, y))
    assert max(abs(a - b) for a, b in zip(edge, inside)) <= 2, f"gutter {edge}, backdrop {inside}"


def test_machine_health_row_header_and_sheet(page, admin_url):
    page.route("**/admin/api/machines/health/detail*", lambda route: _json(route, HEALTH))
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(admin_url, wait_until="load")
        page.click("#tabHub")
        expect(page.locator("#healthMeta")).to_have_attribute("data-tone", "danger")
        expect(page.locator("#healthMeta")).to_have_text(HEALTH["reason"])
        expect(page.locator("#hubHeadLine")).to_contain_text("Machine needs action")
        _assert_health_part_whole(page)
        surface(page, "hub.health-row")

        page.click("#healthOpenBtn")
        sheet = page.locator("#healthSheet")
        expect(sheet).to_be_visible()
        surface(page, "hub.health-sheet")
        expect(sheet.locator("[data-health-verdict]")).to_have_text("act")
        expect(sheet).to_contain_text("Suggested: No reboot")
        expect(sheet).to_contain_text("15800 of 16384 (96.4%)")
        expect(sheet).to_contain_text("client.exe 15000")
        expect(sheet).to_contain_text("TCP ran out of ephemeral ports (event 4231)")
        expect(sheet).to_contain_text("120 GB of 1000 GB (12%)")
        expect(sheet).to_contain_text("not sent: no channel")
        # The sheet fits the phone: nothing runs off its right edge.
        overflow = page.evaluate(
            "() => { const b = document.getElementById('healthSheetBody'); return b.scrollWidth - b.clientWidth; }")
        assert overflow <= 1, overflow
        page.click("#healthSheet [data-close-dialog]")
        expect(sheet).to_be_hidden()

    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        page.set_viewport_size({"width": 1440, "height": 900})
        page.goto(admin_url, wait_until="load")
        page.click("#healthOpenBtn")
        sheet = page.locator("#healthSheet")
        expect(sheet).to_be_visible()
        _assert_window_dimmed_to_the_edge(page)
        sheet.locator(".info-button").click()
        expect(page.locator("#infoSheet")).to_be_visible()
        _assert_window_dimmed_to_the_edge(page)
        page.click("#infoSheetCloseBtn")
        page.click("#healthSheet [data-close-dialog]")
        page.click("#paneHub .home-settings")
        expect(page.locator("#settingsDialog")).to_be_visible()
        _assert_window_dimmed_to_the_edge(page)


def test_a_warming_probe_after_a_start_is_not_a_header_exception(page, admin_url):
    reason = "The disk reading is warming: the first disk counter window is still open, so it is not confirmed fine"
    warming = {**HEALTH, "verdict": "unknown", "reason": reason, "fix": None, "samples": 1,
               "coverage": {"memory": "ok", "tcp": "ok", "disk": "warming", "processes": "ok"},
               "findings": [{"level": "unknown", "kind": "probe", "metric": "disk", "value": None,
                             "process": None, "reason": reason, "fix": None}]}
    page.route("**/admin/api/machines/health/detail*", lambda route: _json(route, warming))
    page.goto(admin_url, wait_until="load")
    page.click("#tabHub")
    # The row still says what is not confirmed; only the header stays quiet.
    expect(page.locator("#healthMeta")).to_have_text(reason)
    expect(page.locator("#hubHeadLine")).not_to_contain_text("ealth")


def test_a_failed_health_read_is_not_confirmed(page, admin_url):
    page.route("**/admin/api/machines/health/detail*", lambda route: _json(route, {"detail": "boom"}, 500))
    page.set_viewport_size({"width": 360, "height": 800})
    page.goto(admin_url, wait_until="load")
    page.click("#tabHub")
    expect(page.locator("#healthMeta")).to_have_text("Not confirmed: the health read failed")
    expect(page.locator("#hubHeadLine")).to_contain_text("Health unknown")
    _assert_health_part_whole(page)


def test_models_at_startup_saves_one_flip_and_reverts_a_refused_one(page, admin_url):
    patches = []

    def startup(route):
        if route.request.method == "PATCH":
            body = json.loads(route.request.post_data or "{}")
            patches.append(body)
            if body["id"] == "whisp":
                return _json(route, {"detail": "config/models.local.yaml: must be a YAML mapping"}, 409)
            models = [{**m, "with_hub": body["with_hub"]} if m["id"] == body["id"] else m
                      for m in STARTUP["models"]]
            return _json(route, {"ok": True, "models": models})
        return _json(route, STARTUP)

    page.route("**/admin/api/startup*", startup)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(admin_url, wait_until="load")
    page.click("#paneHub .home-settings")
    expect(page.locator("#startupSummary")).to_have_text("2 of 2 start with the hub")
    wait_for_settings_rows(page)
    surface(page, "settings.startup")
    page.click('[data-settings="startup"]')
    expect(page.locator("#settingsPage-startup")).to_be_visible()
    surface(page, "settings.startup-page")

    qwen = page.locator('[data-startup-id="qwen"] [role="switch"]')
    expect(qwen).to_have_attribute("aria-checked", "true")
    qwen.click()
    expect(qwen).to_have_attribute("aria-checked", "false")
    expect(page.locator("#startupSummary")).to_have_text("1 of 2 start with the hub")
    assert patches == [{"id": "qwen", "with_hub": False}]

    whisp = page.locator('[data-startup-id="whisp"] [role="switch"]')
    whisp.click()
    expect(page.locator("#toast")).to_contain_text("must be a YAML mapping")
    expect(whisp).to_have_attribute("aria-checked", "true")
