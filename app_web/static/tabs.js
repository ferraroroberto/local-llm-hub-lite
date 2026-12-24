/* Three-tab switcher: Hub | Models | Playground.
 *
 * Thin adapter over the vendored fleet nav (_vendored/shell/nav/nav-tabs.js).
 * The vendored component owns tab discovery, ARIA +
 * roving tabindex, localStorage persistence, scroll reset, and the iOS
 * pin behaviour; this file only bridges it to the app's existing
 * onTabChange/setTab API and mirrors the active tab into state.tab.
 */

import { state, TAB_KEY } from './shared/state.js';
import { initNavTabs } from './_vendored/shell/nav/nav-tabs.js';

const onTabChangeCallbacks = [];
let nav = null;

export function onTabChange(fn) { onTabChangeCallbacks.push(fn); }

export function setTab(tab) { if (nav) nav.setTab(tab); }

export function wireTabs() {
  nav = initNavTabs({
    storageKey: TAB_KEY,
    onChange: function (tab) {
      state.tab = tab;
      onTabChangeCallbacks.forEach(function (fn) { try { fn(tab); } catch (_) {} });
    },
  });
  // An in-page shortcut to another tab (an empty state's "Send a test request").
  document.querySelectorAll('[data-open-tab]').forEach(function (btn) {
    btn.addEventListener('click', function () { setTab(btn.dataset.openTab); });
  });
}
