/* Entry point: boots the SPA. Each module exposes named functions; this
 * file sequences boot, polling, and tab-change driven start/stop of
 * background event streams.
 */

import { state, els, STATUS_POLL_MS, MODELS_POLL_MS } from './shared/state.js';
import { jsonApi, postStatus, tokenFromUrl, writeToken, setSignInHandler, toast } from './shared/api.js';
import { initRestartSheet } from './_vendored/shell/page-foot/restart-sheet.js';
import { initStartupUpdate } from './_vendored/shell/page-foot/startup-update.js';
import { buildReadoutText } from './_vendored/shell/page-foot/page-foot.js';
import { initBuildWatch } from './_vendored/shell/build-watch/build-watch.js';
import { startPoll } from './_vendored/data/poll/poll.js';
import { wireTabs, onTabChange } from './tabs.js';
import { wireInfoSheet } from './shared/rows.js';
import { wireUsageLog } from './shared/usage.js';
import { wireHub, fetchHubStatus, startHubStreams, stopHubStreams, renderSparklines, renderHeadLine } from './hub/hub.js';
import { wireHealth, fetchHealth, HEALTH_POLL_MS } from './hub/health.js';
import { wireModels, fetchModels, onModelsTabOpen, paintLastGoodModels } from './models/models.js';
import { wireRolesCard } from './models/roles_card.js';
import { wireTheme } from './shared/theme.js';
import { wireWorkerPools } from './settings/pools.js';
import { wireSettings, fetchInstallStatus } from './settings/settings.js';
import { wireCopilotUsage } from './hub/copilot_usage.js';
import { wirePlayground, fetchPlaygroundModels } from './playground/playground.js';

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
  wireInfoSheet();
  wireHub();
  wireHealth();
  wireModels();
  wireRolesCard();
  wireCopilotUsage();
  wirePlayground();
  wireWorkerPools();
  wireSettings();

  // Paint the last good models list now; the live read below replaces it.
  paintLastGoodModels();

  // Register the tab-change hook BEFORE wiring the nav: the vendored
  // component restores the persisted tab during wireTabs() and fires
  // onChange for it, which is what starts the right streams/polls.
  onTabChange(function (tab) {
    if (tab === 'hub') {
      if (!document.hidden) startHubStreams();
      renderSparklines();
    } else {
      stopHubStreams();
    }
    if (tab === 'models') onModelsTabOpen();
  });
  onTabChange(wireUsageLog().trackView);
  wireTabs();
  // The Hub tab's two streams push for as long as they are open, so a hidden
  // tab closes them and showing it again reopens them (each re-seeds itself).
  // Wired before the first reads, which can take seconds, so a tab hidden
  // during boot closes them too.
  document.addEventListener('visibilitychange', function () {
    if (document.hidden) stopHubStreams();
    else if (state.tab === 'hub') startHubStreams();
  });

  // Before the first reads, which can take seconds: until it is wired, a tap on Restart now is lost.
  initRestartSheet({
    fetchJson: jsonApi, postJson: postStatus,
    endpoint: '/admin/api/restart', versionEndpoint: '/admin/api/version',
    checkEndpoint: '/admin/api/restart/check', pullEndpoint: '/admin/api/restart/pull',
  });

  await Promise.allSettled([
    fetchVersion(),
    fetchHubStatus(),
    fetchModels(),
    fetchInstallStatus(),
    fetchPlaygroundModels(),
    refreshHealth(),
  ]);
  // Once per process start: "Update available · Pull and restart" when the checkout is behind.
  initStartupUpdate({
    fetchJson: jsonApi, postJson: postStatus,
    endpoint: '/admin/api/restart', startupEndpoint: '/admin/api/restart/startup-check',
    pullEndpoint: '/admin/api/restart/pull', versionEndpoint: '/admin/api/version',
  });

  // Poll loops — light, no SSE for these
  // Self-scheduling, single-flight, paused while the page is hidden.
  startPoll(fetchHubStatus, STATUS_POLL_MS);
  startPoll(function () {
    if (state.tab === 'hub') return refreshHealth();
  }, HEALTH_POLL_MS);
  startPoll(function () {
    if (state.tab === 'models') return fetchModels();
  }, MODELS_POLL_MS);
  // "New version available · Reload" when a deploy lands under an open page.
  initBuildWatch({ endpoint: '/admin/api/version', fetchJson: jsonApi });
}

/* The health read also repaints the Hub header line, which carries its verdict. */
async function refreshHealth() {
  await fetchHealth();
  renderHeadLine();
}

async function resumeAfterLogin() {
  toast('Signed in.', 'good');
  await Promise.allSettled([
    fetchHubStatus(),
    fetchModels(),
    fetchInstallStatus(),
    fetchPlaygroundModels(),
    refreshHealth(),
  ]);
  if (state.tab === 'hub') startHubStreams();
}

window.addEventListener('DOMContentLoaded', function () {
  boot().catch(function (err) {
    console.error('boot failed', err);
  });
});
