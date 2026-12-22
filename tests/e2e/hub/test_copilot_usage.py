"""End-to-end test of the Copilot usage card on the Hub tab.

The reading is proven in ``tests/usage/test_copilot_usage.py``;
``/admin/api/copilot/usage`` is mocked here so this proves the app's wiring: the
card reads only when opened, a number the hub could not establish reads "unknown"
rather than 0, and the table fits a phone.
"""

from __future__ import annotations

import json

from playwright.sync_api import expect

from tests.e2e._surface import surface


def _source(source_id: str, label: str, week: tuple, month: tuple, reason=None) -> dict:
    return {
        "id": source_id, "label": label, "state": "unknown" if reason else "ok", "reason": reason,
        "windows": {
            "7": {"sessions": week[0], "requests": week[1]},
            "30": {"sessions": month[0], "requests": month[1]},
        },
        "unreadable_files": 0, "sessions_without_totals": 0,
    }


_USAGE = {
    "read_at": 1_780_000_000,
    "sources": [
        _source("cli", "Copilot CLI", (0, 0), (12, 340)),
        _source("vscode", "VS Code chat", (None, None), (None, None), "no session folder found"),
    ],
}


def test_copilot_usage_shows_counts_and_unknown(page, admin_url):
    asks = []

    def _usage(route):
        asks.append(1)
        route.fulfill(status=200, content_type="application/json", body=json.dumps(_USAGE))

    page.route("**/admin/api/copilot/usage", _usage)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(admin_url, wait_until="load")
    card = page.locator("#copilotUsageCard")
    expect(card).to_be_visible()
    assert asks == [], "the card must not read while folded"

    card.locator("summary").click()
    cli = card.locator('tbody[data-source="cli"]')
    expect(cli.locator('tr[data-field="sessions"] td')).to_have_text(["Sessions", "0", "12"])
    expect(cli.locator('tr[data-field="requests"] td')).to_have_text(["Requests", "0", "340"])
    other = card.locator('tbody[data-source="vscode"]')
    expect(other.locator('tr[data-field="requests"] td')).to_have_text(["Requests", "unknown", "unknown"])
    expect(card).to_contain_text("VS Code chat: no session folder found.")
    expect(card).to_contain_text("session files at")
    surface(page, "hub.copilot-usage")
    assert page.evaluate("(b => b.scrollWidth <= b.clientWidth)(document.querySelector('#copilotUsage .counters-wrap'))")
