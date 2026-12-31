/* Settings: the gear on every pane opens the vendored full Settings page
 * (settings-group): Display (text size, theme), Startup (which models come
 * up with the hub, startup.js), Performance (worker pool sizes), Health (Health & install), Data structure (the hub's database,
 * data_structure.js), Security (the sign-in password) and About (build, process id, Update automatically).
 *
 * A row with a body (Worker pools, Health & install) opens it as a fitted sheet
 * over the page, on every width. Text size keeps the vendored control and its
 * `llmhub.textsize` key; the pre-paint boot script in index.html stamps it
 * before first paint.
 */

import { els, state } from '../shared/state.js';
import { jsonApi, postJson, postStatus, toast, escapeHtml } from '../shared/api.js';
import { icon } from '../_vendored/shell/icons/icons.js';
import { bindTextSize } from '../_vendored/shell/text-size/text-size.js';
import { fmtBuildTime } from '../_vendored/shell/page-foot/page-foot.js';
import { bindAutoUpdate } from '../_vendored/shell/auto-update/auto-update.js';
import { bindSecuritySettings } from '../_vendored/access/security-settings/security-settings.js';
import { openRestartSheet } from '../_vendored/shell/page-foot/restart-sheet.js';
import { fetchWorkerPools } from './pools.js';
import { fetchStartup } from './startup.js';
import { renderHeadLine as renderHubHeadLine } from '../hub/hub.js';
import { wireDataStructure } from './data_structure.js';

const APP_PREFIX = 'llmhub';

// --------------------------------------------------------- sheets
/* Open one group's body as its fitted sheet over the page. */
function openSheet(key) {
  const sheet = document.getElementById('settingsPage-' + key);
  if (!sheet || sheet.open) return;
  // The boot read can fail (or still be running); a list already drawn is kept.
  if (key === 'health' && !state.installChecks.length) fetchInstallStatus();
  sheet.showModal();
}

function syncAbout() {
  const v = state.version || {};
  if (els.aboutBuild) {
    const sha = v.git_sha || 'unknown';
    const ts = fmtBuildTime(v.built_at || '');
    els.aboutBuild.title = els.aboutBuild.textContent = ts ? sha + ' · ' + ts : sha;
  }
}

// --------------------------------------------------------- Health & install
// `fresh` skips the server's in-memory report: Re-check asks for a new battery run.
export async function fetchInstallStatus(fresh) {
  try {
    const body = await jsonApi('/admin/api/install/status' + (fresh ? '?fresh=1' : ''));
    state.installChecks = body.checks || [];
    renderInstall(body);
  } catch (_) {
    if (els.installSummary) {
      els.installSummary.textContent = 'not confirmed';
      delete els.installSummary.dataset.tone;
    }
    // Rows from an earlier read would pass for this one's answer.
    state.installChecks = [];
    if (els.installRows) els.installRows.innerHTML = '<p class="settings-note muted">The checks could not be read. Re-check tries again.</p>';
  }
  renderHubHeadLine();
}

function renderInstall(body) {
  if (!els.installRows || !els.installSummary) return;
  const checks = body.checks || [];
  const overall = body.worst_status || 'ok';
  const failing = checks.filter(function (c) { return c.status === 'missing' || c.status === 'error'; }).length;
  // The row's value: a failing check is the exception and takes its tone.
  els.installSummary.textContent = failing
    ? failing + (failing === 1 ? ' check failing' : ' checks failing') + ' of ' + checks.length
    : checks.length + (checks.length === 1 ? ' check · ' : ' checks · ') + (overall === 'warn' ? 'with warnings' : 'all pass');
  if (failing) els.installSummary.dataset.tone = 'attention';
  else delete els.installSummary.dataset.tone;
  els.installRows.innerHTML = '';
  // The one filled button is a repair: offer it only once a check has something to fix (J-02).
  if (els.installFixAllBtn) {
    els.installFixAllBtn.hidden = !checks.some(function (c) {
      return c.fix_id && (c.status === 'missing' || c.status === 'error');
    });
  }
  checks.forEach(function (c) {
    const r = document.createElement('div');
    r.className = 'install-row install-' + c.status;
    const glyph = c.status === 'ok' ? icon('circle-check')
      : c.status === 'warn' ? icon('triangle-alert')
      : c.status === 'missing' ? icon('circle-help')
      : icon('circle-x');
    r.innerHTML =
      '<span class="install-glyph">' + glyph + '</span>' +
      '<span class="install-label">' + escapeHtml(c.label) + '</span>' +
      '<span class="install-detail muted small">' + escapeHtml(c.detail || '') + '</span>';
    if (c.fix_id && (c.status === 'missing' || c.status === 'error')) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.setAttribute('data-track', 'install-fix-item');
      btn.className = 'button-ghost';
      btn.innerHTML = icon('wrench') + escapeHtml(c.fix_label || 'Fix');
      btn.addEventListener('click', async function () {
        btn.disabled = true;
        btn.textContent = 'Running…';
        try {
          await postJson('/admin/api/install/fix', { fix_id: c.fix_id });
          toast('Fixed ' + c.id, 'good');
          await fetchInstallStatus();
        } catch (exc) {
          toast(String(exc.message || exc), 'error');
          btn.disabled = false;
          btn.innerHTML = icon('wrench') + 'Retry';
        }
      });
      r.appendChild(btn);
    }
    els.installRows.appendChild(r);
  });
}

function wireInstall() {
  if (els.installFixAllBtn) {
    els.installFixAllBtn.addEventListener('click', async function () {
      els.installFixAllBtn.disabled = true;
      const original = els.installFixAllBtn.innerHTML;
      els.installFixAllBtn.textContent = 'Running…';
      try {
        const body = await postJson('/admin/api/install/fix-all', {});
        const ran = (body && body.ran) || [];
        const failed = ran.filter(function (r) { return !r.ok; });
        if (failed.length) {
          toast('Fix-all: ' + failed.map(function (r) { return r.fix_id + ' (' + r.error + ')'; }).join(', '), 'error');
        } else {
          toast('Fix-all complete.', 'good');
        }
        await fetchInstallStatus();
      } catch (exc) {
        toast(String(exc.message || exc), 'error');
      } finally {
        els.installFixAllBtn.disabled = false;
        // security-exempt: restores this button's own static markup, read before the request; no outside text.
        els.installFixAllBtn.innerHTML = original;
      }
    });
  }
  if (els.installRefreshBtn) {
    els.installRefreshBtn.addEventListener('click', function () { fetchInstallStatus(true); });
  }
}

// --------------------------------------------------------- wiring
export function wireSettings() {
  const dialog = els.settingsDialog;
  if (!dialog || !dialog.showModal) return;
  if (els.textSizeControl) bindTextSize(els.textSizeControl, APP_PREFIX);
  const autoUpdateRow = document.getElementById('autoUpdateRow');
  if (autoUpdateRow) {
    bindAutoUpdate(autoUpdateRow, {
      endpoint: '/admin/api/restart/auto-update', fetchJson: jsonApi, postJson: postStatus,
    });
  }
  const structure = wireDataStructure();
  // Bound at the first open, not at boot: by then a remote caller has signed in, so the row's
  // one read of the route answers.
  let securityBound = false;
  function bindSecurity() {
    if (securityBound) return;
    securityBound = true;
    bindSecuritySettings(document.getElementById('securityPasswordRow'), {
      endpoint: '/admin/api/security/password', fetchJson: jsonApi, postJson: postStatus,
      restart: openRestartSheet,
    });
  }
  document.querySelectorAll('.home-settings').forEach(function (btn) {
    btn.addEventListener('click', function () {
      syncAbout();
      fetchWorkerPools();
      fetchStartup();
      if (structure) structure.refresh();
      bindSecurity();
      dialog.showModal();
    });
  });
  if (els.settingsCloseBtn) els.settingsCloseBtn.addEventListener('click', function () { dialog.close(); });
  dialog.addEventListener('click', function (ev) {
    const link = ev.target.closest('.settings-link');
    if (link) openSheet(link.dataset.settings);
  });
  document.querySelectorAll('.settings-sheet [data-sheet-close]').forEach(function (btn) {
    btn.addEventListener('click', function () { btn.closest('dialog').close(); });
  });
  wireInstall();
}
