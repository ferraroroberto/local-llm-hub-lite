"""End-to-end test of Settings › Data structure.

The viewer's behaviour is proven in project-scaffolding and the route in
``tests/data_structure/test_schema_route.py``; ``/admin/api/schema`` is mocked here
so this proves the app's wiring: it reads only when Settings opens, the row opens the
vendored sheet with its list and diagram, and Copy Mermaid works on a plain-http
page, where the Clipboard API is missing and the copy runs inside the open modal.
"""

from __future__ import annotations

import json

from playwright.sync_api import expect

from tests.e2e._surface import surface


def _column(name: str, pk: int = 0) -> dict:
    return {"name": name, "type": "INTEGER", "pk": pk, "not_null": False, "generated": False}


_DATABASES = {
    "databases": [
        {
            "id": "usage", "label": "Usage log", "state": "ok", "reason": None,
            "tables": [
                {"name": "jobs", "kind": "table", "indexes": [], "columns": [_column("id", 1)]},
                {"name": "runs", "kind": "table", "indexes": [], "columns": [_column("id", 1), _column("job_id")]},
            ],
            "links": [{"from": "runs", "columns": ["job_id"], "to": "jobs", "to_columns": ["id"],
                       "kind": "inferred", "one": False, "optional": True, "known": True}],
        },
    ],
}

# What a plain-http page offers: no Clipboard API. The copy event records what the
# fallback's selection actually held, which is empty when the textarea cannot take focus.
_PLAIN_HTTP_CLIPBOARD = """() => {
  Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
  document.addEventListener('copy', () => { window.__copied = document.activeElement.value || ''; });
}"""


def test_data_structure_lists_the_database_and_copies_mermaid(page, admin_url):
    asks = []

    def _schema(route):
        asks.append(1)
        route.fulfill(status=200, content_type="application/json", body=json.dumps(_DATABASES))

    page.route("**/admin/api/schema", _schema)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(admin_url, wait_until="load")
    expect(page.locator("#hubUptime")).not_to_have_text("—")
    assert asks == [], "nothing may read before Settings opens"

    page.click("#paneHub .home-settings")
    row = page.locator("#dataStructure").locator(".data-structure-row")
    expect(row).to_contain_text("Usage log")
    expect(row).to_contain_text("2 tables")

    row.click()
    sheet = page.locator(".data-structure-sheet")
    expect(sheet.locator(".schema-row")).to_have_count(2)
    surface(page, "settings.data-structure-sheet")

    page.evaluate(_PLAIN_HTTP_CLIPBOARD)
    sheet.locator(".schema-copy").click()
    expect(sheet.locator(".schema-status")).to_have_text("Mermaid copied")
    copied = page.evaluate("() => window.__copied || ''")
    assert copied.startswith("erDiagram") and "runs" in copied, copied

    sheet.locator('[data-view="diagram"]').click()
    expect(sheet.locator(".schema-box")).to_have_count(2)
    assert page.evaluate("(b => b.scrollWidth <= b.clientWidth)(document.querySelector('.schema-body'))")

    sheet.locator(".schema-done").click()
    expect(sheet).to_be_hidden()
