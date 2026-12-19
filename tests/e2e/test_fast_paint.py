"""End-to-end test of the admin page's fast first paint and its hidden-tab behaviour.

What this locks in:
  * a relaunch paints the last good models list from localStorage while the
    live read is still out, and the header line says it is not confirmed;
  * a hidden tab closes the Hub tab's two event streams, and showing it again
    reopens them.
"""

from __future__ import annotations

import json

from tests.e2e.test_models_tab import MODELS

_CACHE_KEY = "llmhub-lite.lastgood.models"

# Records every event-stream fetch the page opens, so the test can read whether each is still open.
_TRACK_STREAMS = """
(() => {
  const real = window.fetch;
  window.__streams = [];
  window.fetch = function (url, init) {
    const signal = init && init.signal;
    if (signal && String(url).includes('/admin/api/hub/')) {
      window.__streams.push({ url: String(url), signal });
    }
    return real.apply(this, arguments);
  };
})();
"""

# Tells the page it is hidden or shown, as a backgrounded tab or a locked phone would.
_SET_HIDDEN = """\
(hidden) => {
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden });
  Object.defineProperty(document, 'visibilityState', {
    configurable: true, get: () => (hidden ? 'hidden' : 'visible') });
  document.dispatchEvent(new Event('visibilitychange'));
}
"""

_OPEN_HUB_STREAMS = (
    "window.__streams.filter(s => !s.signal.aborted).length"
)


def test_relaunch_paints_the_last_good_models_list_before_the_live_read(page, admin_url):
    cached = json.dumps({"v": 1, "body": MODELS})
    page.add_init_script(f"localStorage.setItem({json.dumps(_CACHE_KEY)}, {json.dumps(cached)});")
    held = []
    # The live read never answers, so only the cached copy can draw the rows.
    page.route("**/admin/api/models", lambda route: held.append(route))

    page.goto(admin_url, wait_until="load")
    page.click("#tabModels")
    page.click('#modelsScope [data-scope="all"]')
    page.wait_for_function(
        "document.querySelectorAll('#modelsList .model-row').length === 3", timeout=10000)
    assert "Spare Model" in page.inner_text("#modelsList")
    assert "not confirmed" in page.inner_text("#modelsHeadLine")
    assert held, "the live models read was never sent"


def test_hidden_tab_closes_the_hub_streams_and_reopens_them(page, admin_url):
    page.add_init_script(_TRACK_STREAMS)
    page.goto(admin_url, wait_until="load")
    page.click("#tabHub")
    page.wait_for_function(f"{_OPEN_HUB_STREAMS} === 2", timeout=10000)

    page.evaluate(_SET_HIDDEN, True)
    page.wait_for_function(f"{_OPEN_HUB_STREAMS} === 0", timeout=5000)

    page.evaluate(_SET_HIDDEN, False)
    page.wait_for_function(f"{_OPEN_HUB_STREAMS} === 2", timeout=5000)
