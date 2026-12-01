"""Layout of the Settings › Health & install rows on a phone.

Route-intercepts the status endpoint so the failing rows exist whatever this
machine has installed. A row with a Fix button must read like one without: the
label and detail keep the row's width and the button sits below them.
"""

from __future__ import annotations

import json

PHONE_VIEWPORT = {"width": 390, "height": 844}

# The detail carries a long path with no spaces, as the real "expected at" text does.
FAKE_STATUS = {
    "worst_status": "missing",
    "checks": [
        {"id": "python", "label": "Python version", "status": "ok", "detail": "3.12.4"},
        {
            "id": "llama_cpp",
            "label": "llama.cpp binary installed",
            "status": "missing",
            "detail": "expected at " + "\\".join(["hub", "vendor", "llama.cpp", "llama-server"] * 3),
            "fix_id": "llama_cpp",
            "fix_label": "scripts/install_llama_cpp.py (downloads the platform-matching release)",
        },
    ],
}

_BOXES_JS = """
() => Array.from(document.querySelectorAll('#installRows .install-row')).map(row => {
  const box = el => el && el.getBoundingClientRect().toJSON();
  const detail = row.querySelector('.install-detail');
  return {
    row: box(row),
    label: box(row.querySelector('.install-label')),
    detail: box(detail),
    detailOverflow: detail.scrollWidth - detail.clientWidth,
    button: box(row.querySelector('button')),
  };
})
"""


def test_fix_button_does_not_squeeze_the_row_on_a_phone(page, admin_url):
    page.set_viewport_size(PHONE_VIEWPORT)
    page.route(
        "**/admin/api/install/status",
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps(FAKE_STATUS)
        ),
    )
    page.goto(admin_url, wait_until="load")
    page.click("#paneHub .home-settings")
    page.click('#settingsDialog .settings-link[data-settings="health"]')
    page.wait_for_selector("#installRows .install-row button", state="visible", timeout=10000)

    plain, fixable = page.evaluate(_BOXES_JS)

    # The glyph column is as narrow as on a row without a button.
    assert abs(fixable["label"]["left"] - plain["label"]["left"]) < 1, (plain, fixable)
    assert fixable["detail"]["right"] <= fixable["row"]["right"] + 1, fixable
    assert fixable["detail"]["width"] > fixable["row"]["width"] * 0.8, fixable
    assert fixable["detailOverflow"] <= 0, fixable
    # The button has its own line, inside the row.
    assert fixable["button"]["top"] >= fixable["detail"]["bottom"], fixable
    assert fixable["button"]["right"] <= fixable["row"]["right"] + 1, fixable
