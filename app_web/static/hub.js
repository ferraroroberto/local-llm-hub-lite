/* Hub tab: a glance card and one Activity feed.
 *
 * The tab answers "is the hub serving, and is anything failing" first:
 *   - the glance card: requests, errors and median latency since hub start
 *     (the hub keeps no longer history, so it names its window), one load
 *     sparkline whose series a segmented control swaps, and the uptime;
 *   - one Activity feed of shared rows (rows.js) over the hub request stream,
 *     Requests or Errors, chosen in its Filters & sort sheet; every row opens
 *     that request's sheet. By model (the per-model counters and their
 *     summary) and the server log open from the feed's foot.
 * Machine health (health.js) opens from the feed's foot too, and a verdict
 * that is not fine reaches this tab's header line. Health & install and the
 * process id live in Settings; a failing install check still reaches the
 * header line.
 */

import { els, state, STATS_POLL_MS } from './state.js';
import { jsonApi, eventStream, escapeHtml, fmtClock, fmtDuration, renderCounterTable, shortGpu, modelLabelText, applyListFilter, tokPair, isAuthError } from './api.js';
import { icon } from './_vendored/icons/icons.js';
import { startPoll } from './_vendored/poll/poll.js';
import { row, setHeadLine, setFilterTrigger, defineInfo } from './rows.js';
import { healthHeadPart } from './health.js';

// The ring the server keeps, and so the most rows a list here holds.
const FEED_MAX = 50;
// The log sheet's line cap: enough to scroll back through a restart, bounded so
// a chatty hub never grows the page without limit.
const LOG_MAX_LINES = 800;

defineInfo('hub-activity', 'About activity',
  '<p>Every request that passes through this hub: the most recent 50 here, the errors among them '
  + 'under Errors. By model counts every request since the hub started, per model; the counts '
  + 'reset when the hub restarts.</p>'
  + '<p>Audio posted straight to the speech server on <code>:8022</code> bypasses the hub, '
  + 'so it is neither listed nor counted.</p>');

function fmtMs(ms) {
  if (ms == null || !Number.isFinite(ms)) return '—';
  return ms >= 1000 ? (ms / 1000).toFixed(1) + ' s' : Math.round(ms) + ' ms';
}

// --------------------------------------------------------- status, glance, By model
/* One 4 s read feeds the header line, the glance figures and the By model
 * sheet: the status payload carries the per-model counters and their summary.
 * A failed read never shows zeros. */
export async function fetchHubStatus() {
  try {
    const body = await jsonApi('/admin/api/hub/status');
    state.status = body;
    state.counters = body.counters || [];
    state.hubStatusOk = true;
    if (els.aboutPid) els.aboutPid.textContent = body.pid || '—';
    if (els.hubUptime) els.hubUptime.textContent = fmtDuration(body.uptime_s, { days: true });
  } catch (exc) {
    if (isAuthError(exc)) return;
    state.hubStatusOk = false;
  }
  renderGlance();
  renderByModel();
  renderHeadLine();
}

/* The header line: what is wrong now (an unreachable hub, the errors in the
 * feed, a failing install check once Settings has run them), else the uptime. */
export function renderHeadLine() {
  const el = els.hubHeadLine;
  if (!el) return;
  if (state.hubStatusOk === null) { setHeadLine(el, [], 'Reading hub…'); return; }
  const parts = [];
  if (state.hubStatusOk === false) parts.push({ text: 'Hub unreachable', tone: 'danger' });
  const health = healthHeadPart();
  if (health) parts.push(health);
  const errs = (state.recentErrors || []).length;
  if (errs) parts.push({ text: errs + (errs === 1 ? ' error' : ' errors'), tone: 'attention' });
  const failing = (state.installChecks || []).filter(function (c) {
    return c.status === 'missing' || c.status === 'error';
  }).length;
  if (failing) parts.push({ text: failing + (failing === 1 ? ' install check failing' : ' install checks failing'), tone: 'attention' });
  const up = state.status && Number.isFinite(state.status.uptime_s)
    ? 'Up ' + fmtDuration(state.status.uptime_s, { days: true }) : 'Serving';
  setHeadLine(el, parts, up);
}

function summary() {
  return state.hubStatusOk === true && state.status ? state.status.summary || null : null;
}

function renderGlance() {
  const s = summary();
  if (els.hubReqCount) els.hubReqCount.textContent = s ? String(s.requests) : '—';
  if (els.hubErrCount) {
    els.hubErrCount.textContent = s ? String(s.errors) : '—';
    els.hubErrCount.dataset.tone = s && s.errors ? 'attention' : '';
  }
  if (els.hubP50) els.hubP50.textContent = s ? fmtMs(s.p50_ms) : '—';
  if (els.hubWindow) {
    els.hubWindow.textContent = s
      ? 'since start · ' + fmtDuration(s.since_uptime_s, { days: true })
      : (state.hubStatusOk === false ? 'since start · not confirmed' : 'since start · reading…');
  }
}

function renderByModel() {
  renderCounterTable(els.countersTable, state.counters);
  const s = summary();
  const text = s
    ? s.requests + ' req · ' + (s.requests ? ((s.errors / s.requests) * 100).toFixed(1) : '0.0') + '% err · since '
      + fmtDuration(s.since_uptime_s, { days: true })
    : (state.hubStatusOk === false ? 'Not confirmed — the counters could not be read.' : 'Reading…');
  if (els.hubByModelSummary) els.hubByModelSummary.textContent = text;
  if (els.byModelMeta) els.byModelMeta.textContent = text;
}

// --------------------------------------------------------- activity feed
function prependRequest(rec) {
  // Dedup by ts. The SSE seed (20 most-recent records) is re-sent every
  // time the EventSource (re)connects — and the browser auto-reconnects
  // after network blips, a tab-switch round-trip, or any uvicorn keepalive
  // drop. Without dedup each reconnect duplicates whatever's still in the
  // server-side ring. `ts` is the middleware's wall-clock float seconds,
  // unique per request because the recording `finally` only fires once.
  const isDup = function (arr) {
    return rec && rec.ts != null && arr.some(function (r) { return r.ts === rec.ts; });
  };
  if (!isDup(state.liveRequests)) {
    state.liveRequests = [rec].concat(state.liveRequests).slice(0, FEED_MAX);
    renderRequests();
  }
  // A stream can fail after its 200, which only error_detail shows.
  if ((rec.status >= 400 || rec.error_detail) && !isDup(state.recentErrors)) {
    state.recentErrors = [rec].concat(state.recentErrors).slice(0, FEED_MAX);
    renderErrors();
    renderHeadLine();
  }
}

function activityMeta(r, withError) {
  const bits = [];
  if (withError && r.error_detail) bits.push(String(r.error_detail).slice(0, 80));
  if (r.backend) bits.push(r.backend);
  if (r.in_tok || r.out_tok) bits.push(tokPair(r.in_tok, r.out_tok) + ' tok');
  bits.push(r.caller || 'unknown caller');
  return bits.join(' · ');
}

/* One request on the shared row: the model first, the latency, the meta, the
 * clock last. A failure's status is its chip. Every row opens its sheet. */
function activityRow(r, withError) {
  const failed = r.status >= 400;
  return row({
    cls: 'activity-row',
    attrs: ' data-ts="' + escapeHtml(String(r.ts)) + '"',
    title: modelLabelText(r, '(no model)'),
    lead: fmtMs(r.latency_ms),
    chips: failed ? [{ text: String(r.status), tone: r.status >= 500 ? 'danger' : 'attention' }] : [],
    meta: activityMeta(r, withError),
    mainAttrs: ' data-act="request" data-track="hub-activity-row" aria-haspopup="dialog"',
    trail: '<span class="action-row-trail activity-clock">' + escapeHtml(fmtClock(r.ts) || '—') + '</span>',
  });
}

function renderRequests() {
  const list = els.liveRequestsList;
  if (!list) return;
  list.innerHTML = (state.liveRequests || []).map(function (r) { return activityRow(r, false); }).join('');
  renderActivityChrome();
  applyListFilter(els.liveRequestsFilter, list);
}

function renderErrors() {
  const list = els.recentErrorsList;
  if (!list) return;
  list.innerHTML = (state.recentErrors || []).map(function (r) { return activityRow(r, true); }).join('');
  renderActivityChrome();
  applyListFilter(els.liveRequestsFilter, list);
}

/* The scope control, which list shows, its empty state and the filter's
 * placeholder, the count's one home (design.md action-row). */
function renderActivityChrome() {
  const errorsView = state.activityScope === 'errors';
  const reqs = (state.liveRequests || []).length;
  const errs = (state.recentErrors || []).length;
  if (els.liveRequestsList) els.liveRequestsList.hidden = errorsView;
  if (els.recentErrorsList) els.recentErrorsList.hidden = !errorsView;
  if (els.liveRequestsEmpty) els.liveRequestsEmpty.hidden = errorsView || reqs > 0;
  if (els.recentErrorsEmpty) els.recentErrorsEmpty.hidden = !errorsView || errs > 0;
  if (els.activityScope) {
    els.activityScope.querySelectorAll('.segmented-item').forEach(function (b) {
      b.setAttribute('aria-pressed', String((b.dataset.scope === 'errors') === errorsView));
    });
  }
  setFilterTrigger(els.activityFilterBtn, errorsView ? ['showing errors only'] : []);
  if (els.liveRequestsFilter) {
    els.liveRequestsFilter.placeholder = errorsView
      ? 'Filter ' + errs + (errs === 1 ? ' error' : ' errors') + '…'
      : 'Filter ' + reqs + (reqs === 1 ? ' request' : ' requests') + '…';
  }
}

function setActivityScope(scope) {
  state.activityScope = scope;
  renderActivityChrome();
  applyListFilter(els.liveRequestsFilter, scope === 'errors' ? els.recentErrorsList : els.liveRequestsList);
}

function findRecord(ts) {
  const all = (state.liveRequests || []).concat(state.recentErrors || []);
  return all.find(function (r) { return String(r.ts) === String(ts); });
}

/* One request's sheet: its facts, who sent it, and the error when it failed. */
function openRequest(r) {
  if (!r || !els.requestSheet) return;
  els.requestSheetTitle.textContent = modelLabelText(r, '(no model)');
  const pairs = [
    ['Status', String(r.status)], ['Latency', fmtMs(r.latency_ms)],
    ['Tokens', tokPair(r.in_tok, r.out_tok)], ['Backend', r.backend || '—'],
    ['Path', r.path || '—'], ['Stop reason', r.stop_reason || '—'],
    ['Caller', r.caller || 'unknown caller'], ['Time', fmtClock(r.ts) || '—'],
  ];
  els.requestSheetBody.innerHTML = '<div class="sheet-section">'
    + '<dl class="sheet-pairs">' + pairs.map(function (p) {
      return '<dt>' + escapeHtml(p[0]) + '</dt><dd>' + escapeHtml(p[1]) + '</dd>';
    }).join('') + '</dl>'
    + (r.error_detail ? '<p class="sheet-meta request-error">' + escapeHtml(String(r.error_detail).slice(0, 500)) + '</p>' : '')
    + '</div>';
  openDialog(els.requestSheet);
}

// --------------------------------------------------------- log tail
let logBuf = [];

function appendLogLine(line) {
  if (state.logPaused) return;
  logBuf.push(line);
  if (logBuf.length > LOG_MAX_LINES) logBuf = logBuf.slice(-LOG_MAX_LINES);
  const pre = els.hubLog;
  if (!pre) return;
  pre.textContent = logBuf.join('\n');
  pre.scrollTop = pre.scrollHeight;
}

// --------------------------------------------------------- streams
export function startHubStreams() {
  stopHubStreams();
  state.hubStreamCtl = eventStream('/admin/api/hub/requests/stream', {
    message: function (data) {
      if (!data || typeof data !== 'object') return;
      prependRequest(data);
    },
  });
  state.hubLogStreamCtl = eventStream('/admin/api/hub/log/tail', {
    message: function (data) {
      if (typeof data === 'string') appendLogLine(data);
    },
  });
}

export function stopHubStreams() {
  if (state.hubStreamCtl) { try { state.hubStreamCtl.close(); } catch (_) { /* already closed */ } state.hubStreamCtl = null; }
  if (state.hubLogStreamCtl) { try { state.hubLogStreamCtl.close(); } catch (_) { /* already closed */ } state.hubLogStreamCtl = null; }
}

// --------------------------------------------------------- wiring
function openDialog(dlg) {
  if (dlg && !dlg.open) dlg.showModal();
}

// The Activity card: its filter, scope switch and request rows.
function wireActivity() {
  if (els.liveRequestsFilter) {
    els.liveRequestsFilter.addEventListener('input', function () {
      applyListFilter(els.liveRequestsFilter, state.activityScope === 'errors' ? els.recentErrorsList : els.liveRequestsList);
    });
  }
  if (els.activityScope) {
    els.activityScope.addEventListener('click', function (ev) {
      const seg = ev.target.closest('.segmented-item');
      if (seg) setActivityScope(seg.dataset.scope);
    });
  }
  // Filters & sort: the scope lives in one sheet beside the field; Clear is
  // the default scope (Requests).
  if (els.activityFilterBtn) {
    els.activityFilterBtn.addEventListener('click', function () { openDialog(els.activityFilterSheet); });
  }
  if (els.activityFilterClear) {
    els.activityFilterClear.addEventListener('click', function () { setActivityScope('requests'); });
  }
  [els.liveRequestsList, els.recentErrorsList].forEach(function (list) {
    if (!list) return;
    list.addEventListener('click', function (ev) {
      const main = ev.target.closest('[data-act="request"]');
      if (!main) return;
      const li = main.closest('.activity-row');
      openRequest(findRecord(li && li.dataset.ts));
    });
  });
}

// The feed's foot rows and every Hub sheet's close control.
function wireSheets() {
  if (els.byModelOpenBtn) els.byModelOpenBtn.addEventListener('click', function () { openDialog(els.byModelSheet); });
  if (els.logOpenBtn) {
    els.logOpenBtn.addEventListener('click', function () {
      openDialog(els.logSheet);
      if (els.hubLog) els.hubLog.scrollTop = els.hubLog.scrollHeight;
    });
  }
  document.querySelectorAll('[data-close-dialog]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      const dlg = btn.closest('dialog');
      if (dlg) dlg.close();
    });
  });
  if (els.hubLogPauseBtn) {
    els.hubLogPauseBtn.addEventListener('click', function () {
      state.logPaused = !state.logPaused;
      els.hubLogPauseBtn.innerHTML = state.logPaused ? icon('play') + 'Resume' : icon('pause') + 'Pause';
    });
  }
}

export function wireHub() {
  wireActivity();
  wireSheets();
  if (els.hubSeries) {
    els.hubSeries.addEventListener('click', function (ev) {
      const seg = ev.target.closest('.segmented-item');
      if (!seg) return;
      state.hubSeries = seg.dataset.series;
      drawSparklines();
    });
  }
  renderActivityChrome();
  renderGlance();
  renderHeadLine();
  // STATS_POLL_MS matches the 2 s sample cadence the README documents.
  startPoll(function () {
    if (state.tab === 'hub') return renderSparklines();
  }, STATS_POLL_MS);
}

// --------------------------------------------------------- the glance sparkline
let lastStats = null;
const SERIES = [
  { key: 'cpu', label: 'CPU', value: function (s) { return s.cpu && s.cpu.percent; }, hist: 'cpu_percent' },
  { key: 'gpu', label: 'GPU', gpu: true, value: function (s, g) { return g && g.util_percent; }, hist: 'gpu0_util_percent' },
  { key: 'ram', label: 'RAM', value: function (s) { return s.ram && s.ram.percent; }, hist: 'ram_percent' },
  { key: 'vram', label: 'VRAM', gpu: true, value: function (s, g) { return g && g.vram_percent; }, hist: 'gpu0_vram_percent' },
];

// Also called when the Hub tab activates, so the glance fills at once instead of after one poll gap.
export async function renderSparklines() {
  try {
    lastStats = await jsonApi('/admin/api/hub/stats');
  } catch (_) { /* keep the last reading */ }
  drawSparklines();
}

/* One sparkline for the chosen series; the control above it carries all four
 * current figures, so every history stays one tap away. */
function drawSparklines() {
  const container = els.hubSparklines;
  if (!container) return;
  const stats = lastStats || {};
  const g0 = stats.gpus && stats.gpus.length ? stats.gpus[0] : null;
  const available = SERIES.filter(function (s) { return !s.gpu || g0; });
  const current = available.find(function (s) { return s.key === state.hubSeries; }) || available[0];
  state.hubSeries = current.key;
  if (els.hubSeries) {
    els.hubSeries.innerHTML = available.map(function (s) {
      const v = lastStats ? s.value(stats, g0) : null;
      return '<button type="button" class="segmented-item" data-track="hub-series-' + s.key + '" data-series="' + s.key
        + '" aria-pressed="' + (s === current) + '">' + s.label + ' ' + (Number.isFinite(v) ? Math.round(v) + '%' : '—') + '</button>';
    }).join('');
  }
  const history = stats.history || [];
  const label = current.key === 'vram' && g0 ? 'VRAM ' + shortGpu(g0.name) : (current.key === 'gpu' ? 'GPU util' : current.label);
  container.replaceChildren(buildSparkline({
    label: label,
    value: lastStats ? current.value(stats, g0) : null,
    series: history.map(function (h) { return h[current.hist]; }),
  }));
  // The first live reading has landed: the perf review's "ready" marker.
  if (lastStats) container.dataset.drawn = '1';
}

function buildSparkline(g) {
  const root = document.createElement('div');
  root.className = 'sparkline';
  const series = (g.series || []).filter(function (v) { return v !== null && v !== undefined && !isNaN(v); });
  const max = 100;
  const w = 140, h = 64;
  let path = '';
  if (series.length >= 2) {
    const step = w / (series.length - 1);
    series.forEach(function (v, i) {
      const x = i * step;
      const y = h - (v / max) * h;
      path += (i === 0 ? 'M' : 'L') + x.toFixed(1) + ',' + y.toFixed(1) + ' ';
    });
  }
  // A 2px accent line over a translucent accent area (fill closed down to the
  // baseline). Both pull from the live --accent token so the chart re-themes for free.
  const area = path ? path + 'L' + w + ',' + h + ' L0,' + h + ' Z' : '';
  root.innerHTML =
    '<div class="sparkline-label"><span>' + escapeHtml(g.label) + '</span>' +
    '<span>' + (Number.isFinite(g.value) ? Math.round(g.value) + '%' : '—') + '</span></div>' +
    '<svg viewBox="0 0 ' + w + ' ' + h + '" preserveAspectRatio="none" aria-hidden="true">' +
    (area ? '<path d="' + area + '" fill="color-mix(in srgb, var(--accent) 18%, transparent)" stroke="none"/>' : '') +
    (path ? '<path d="' + path + '" fill="none" stroke="var(--accent)" stroke-width="2" vector-effect="non-scaling-stroke"/>' : '') +
    '</svg>';
  return root;
}
