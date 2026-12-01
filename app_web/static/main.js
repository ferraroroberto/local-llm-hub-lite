/* Entry point: boots the SPA. Each module exposes named functions; this
 * file sequences boot, polling, and tab-change driven start/stop of
 * background event streams.
 */

import { state, els, STATUS_POLL_MS, MODELS_POLL_MS } from './state.js';
import { api, jsonApi, tokenFromUrl, writeToken, setSignInHandler, toast } from './api.js';
import { initRestartSheet } from './_vendored/page-foot/restart-sheet.js';
import { buildReadoutText } from './_vendored/page-foot/page-foot.js';
import { initBuildWatch } from './_vendored/build-watch/build-watch.js';
import { startPoll } from './_vendored/poll/poll.js';
import { wireTabs, onTabChange } from './tabs.js';
import { wireUsageLog } from './usage.js';
import { wireHub, fetchHubStatus, startHubStreams, stopHubStreams, renderSparklines } from './hub.js';
import { wireModels, fetchModels } from './models.js';
import { wireRolesCard } from './roles_card.js';
import { wireTheme } from './theme.js';
import { wireWorkerPools } from './pools.js';
import { wireSettings, fetchInstallStatus } from './settings.js';
import { wireCopilotUsage } from './copilot_usage.js';
import { wirePlayground, fetchPlaygroundModels } from './playground.js';

// The sheet's POST reads the status itself (a refusal is an answer, not an error).
async function postRestart(url, body) {
  let res;
  try {
    res = await api(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  } catch (exc) {
    if (exc && exc.message === 'auth required') return { status: 401, body: null };
    throw exc;
  }
  let data = null;
  try { data = await res.json(); } catch (_) { data = null; }
  return { status: res.status, body: data };
}

async function fetchVersion() {
  try {
    const body = await jsonApi('/admin/api/version');
    state.version = body;
    if (els.buildReadout) {
      els.buildReadout.textContent = buildReadoutText(body.git_sha || 'unknown', body.built_at || '');
    }
  } catch (_) { /* ignore */ }
}

async function boot() {
  const fromUrl = tokenFromUrl();
  if (fromUrl) writeToken(fromUrl);

  setSignInHandler(function () { return resumeAfterLogin(); });
  wireTheme();
  wireHub();
  wireModels();
  wireRolesCard();
  wireCopilotUsage();
  wirePlayground();
  wireWorkerPools();
  wireSettings();

  // Register the tab-change hook BEFORE wiring the nav: the vendored
  // component restores the persisted tab during wireTabs() and fires
  // onChange for it, which is what starts the right streams/polls.
  onTabChange(function (tab) {
    if (tab === 'hub') {
      startHubStreams();
      renderSparklines();
    } else {
      stopHubStreams();
    }
  });
  onTabChange(wireUsageLog().trackView);
  wireTabs();

  await Promise.allSettled([
    fetchVersion(),
    fetchHubStatus(),
    fetchModels(),
    fetchInstallStatus(),
    fetchPlaygroundModels(),
  ]);
  initRestartSheet({
    fetchJson: jsonApi, postJson: postRestart,
    endpoint: '/admin/api/restart', versionEndpoint: '/admin/api/version',
    checkEndpoint: '/admin/api/restart/check', pullEndpoint: '/admin/api/restart/pull',
  });

  // Poll loops — light, no SSE for these
  // Self-scheduling, single-flight, paused while the page is hidden.
  startPoll(fetchHubStatus, STATUS_POLL_MS);
  startPoll(function () {
    if (state.tab === 'models') return fetchModels();
  }, MODELS_POLL_MS);
  // "New version available · Reload" when a deploy lands under an open page.
  initBuildWatch({ endpoint: '/admin/api/version', fetchJson: jsonApi });
}

async function resumeAfterLogin() {
  toast('Signed in.', 'good');
  await Promise.allSettled([
    fetchHubStatus(),
    fetchModels(),
    fetchInstallStatus(),
    fetchPlaygroundModels(),
  ]);
  if (state.tab === 'hub') startHubStreams();
}

window.addEventListener('DOMContentLoaded', function () {
  boot().catch(function (err) {
    console.error('boot failed', err);
  });
});
