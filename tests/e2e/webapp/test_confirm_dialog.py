"""End-to-end test for the shared confirm dialog (confirm_dialog.js).

Force stop on an adopted backend, the last item of its row's menu, is the
destructive action that awaits it. The models list and the force-stop endpoint are route-intercepted, so no
backend runs and nothing is killed.

What this locks in:
  * Force stop opens the themed confirm dialog naming the model and port,
    never the browser's native confirm;
  * the close button sends nothing; the dialog's action button sends exactly
    one force-stop request.
"""

from __future__ import annotations

import json

ADOPTED = {
    "models": [{
        "id": "chat_model", "display_name": "Chat Model", "backend": "llama-server",
        "port": 8021, "pid": 4242, "controllable": True, "ownership": "external",
        "state": "adopted", "aliases": [],
    }],
}


def test_force_stop_asks_in_the_confirm_dialog(page, admin_url):
    posts = []

    def models_handler(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(ADOPTED))

    def force_stop_handler(route):
        posts.append(route.request.method)
        route.fulfill(status=200, content_type="application/json", body="{}")

    page.route("**/admin/api/models", models_handler)
    page.route("**/admin/api/models/chat_model/force-stop", force_stop_handler)
    native = []
    page.on("dialog", lambda d: (native.append(d.type), d.dismiss()))

    # wait_until="load" so wireTabs() has attached before the click.
    page.goto(admin_url, wait_until="load")
    page.click("#tabModels")
    kebab = page.locator('#modelsList .row-kebab')
    kebab.wait_for(state="visible", timeout=10000)
    button = page.locator('[role="menu"] [data-act="force-stop"]')

    def open_force_stop():
        kebab.click()
        button.wait_for(state="visible", timeout=5000)
        button.click()

    open_force_stop()
    dialog = page.locator("#confirmDialog")
    dialog.wait_for(state="visible", timeout=5000)
    assert "Chat Model" in page.inner_text("#confirmDialogTitle")
    assert "8021" in page.inner_text("#confirmDialogBody")
    page.click("#confirmDialogCloseBtn")
    dialog.wait_for(state="hidden", timeout=5000)
    page.wait_for_timeout(200)
    assert posts == [], "closing the dialog must not force-stop"

    open_force_stop()
    dialog.wait_for(state="visible", timeout=5000)
    page.click("#confirmDialogBtn")
    dialog.wait_for(state="hidden", timeout=5000)
    page.wait_for_timeout(300)
    assert posts == ["POST"]
    assert native == [], "Force stop must not use the browser's native confirm"
