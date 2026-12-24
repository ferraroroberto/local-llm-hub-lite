/* Hub tab › Machine health: this computer's resource and port-exhaustion watch.
 *
 * One read of /admin/api/machines/health/detail every 30 s while the Hub tab is
 * shown (the watch itself samples every 30 s, so a faster read sees nothing
 * new). It feeds three places:
 *   - the Machine health row in the Activity card's foot: the verdict's reason;
 *   - the Hub header line: an exception part when the verdict is not fine;
 *   - the Machine health sheet: verdict and suggested fix, every finding, the
 *     ports in use, free space per drive, the port-exhaustion events of the
 *     last hour and the recent alerts with how each was delivered.
 * A failed read never shows the last answer as current: it reads "not confirmed".
 */

import { els, state } from '../shared/state.js';
import { jsonApi, escapeHtml, fmtClock, isAuthError } from '../shared/api.js';
import { defineInfo, infoButton } from '../shared/rows.js';

export const HEALTH_POLL_MS = 30000;

const TONE = { act: 'danger', watch: 'attention' };
const HEAD_TEXT = { act: 'Machine needs action', watch: 'Machine under pressure', unknown: 'Health unknown' };
const DELIVERY = {
  sent: { text: 'sent', tone: '' },
  pending: { text: 'sending…', tone: '' },
  held: { text: 'not re-sent', tone: '' },
  unconfigured: { text: 'not sent: no channel', tone: 'attention' },
  failed: { text: 'send failed', tone: 'danger' },
};

defineInfo('machine-health', 'About machine health',
  '<p>Every 30 seconds the hub reads this computer\'s commit charge and free RAM, the ephemeral '
  + 'ports in use, each disk\'s load, each fixed drive\'s free space and the port-exhaustion events '
  + 'Windows wrote to its System log in the last hour. Nothing here closes, kills or restarts anything.</p>'
  + '<p>A move into <b>act</b> sends one Telegram message through the bot set in '
  + '<code>config/webapp_config.json</code>, at most once per condition every 6 hours. A reading '
  + 'that could not be taken shows as not confirmed, never as fine.</p>');

export async function fetchHealth() {
  try {
    state.health = await jsonApi('/admin/api/machines/health/detail');
    state.healthOk = true;
  } catch (exc) {
    if (isAuthError(exc)) return;
    state.healthOk = false;
  }
  renderHealthRow();
  if (els.healthSheet && els.healthSheet.open) renderHealthSheet();
}

/* Some readings need two samples, so for one interval after a start a verdict
 * can be unknown only because a probe is still warming. */
function onlyWarming(h) {
  const coverage = h.coverage || {};
  return (h.findings || []).every(function (f) { return f.level !== 'unknown' || coverage[f.metric] === 'warming'; });
}

/* The header-line part, or null when there is nothing to say: a fine verdict,
 * or a start that has not finished taking its readings. */
export function healthHeadPart() {
  if (state.healthOk === false) return { text: HEAD_TEXT.unknown, tone: '' };
  const h = state.health;
  if (!h || !h.samples || h.verdict === 'ok' || (h.verdict === 'unknown' && onlyWarming(h))) return null;
  return { text: HEAD_TEXT[h.verdict] || HEAD_TEXT.unknown, tone: TONE[h.verdict] || '' };
}

function renderHealthRow() {
  const meta = els.healthMeta;
  if (!meta) return;
  const h = state.health;
  if (state.healthOk === false) {
    meta.textContent = 'Not confirmed: the health read failed';
    delete meta.dataset.tone;
    return;
  }
  if (!h) { meta.textContent = 'Reading…'; return; }
  meta.textContent = h.verdict === 'ok' ? 'No pressure found · ports, memory, disks' : h.reason;
  if (TONE[h.verdict]) meta.dataset.tone = TONE[h.verdict];
  else delete meta.dataset.tone;
}

function pairs(rows) {
  return '<dl class="sheet-pairs">' + rows.map(function (p) {
    return '<dt>' + escapeHtml(p[0]) + '</dt><dd' + (p[2] ? ' data-tone="' + p[2] + '"' : '') + '>'
      + escapeHtml(p[1]) + '</dd>';
  }).join('') + '</dl>';
}

function section(title, body) {
  return '<div class="sheet-section"><div class="sheet-row"><span class="sheet-row-label">'
    + escapeHtml(title) + '</span></div>' + body + '</div>';
}

/* Why a reading is missing: its unknown finding's reason, else "not read yet". */
function notRead(h, metric) {
  const f = (h.findings || []).find(function (x) { return x.level === 'unknown' && x.metric === metric; });
  return f ? 'Not confirmed: ' + f.reason + '.' : 'Not read yet.';
}

function notReadFor(h, metric) {
  return (h.findings || []).some(function (x) { return x.level === 'unknown' && x.metric === metric; });
}

function portLine(p) {
  return p ? p.used + ' of ' + p.total + ' (' + p.percent + '%)' : 'not measured';
}

function renderHealthSheet() {
  const body = els.healthSheetBody;
  if (!body) return;
  const h = state.health;
  if (!h) {
    body.innerHTML = '<p class="sheet-meta">' + (state.healthOk === false ? 'Not confirmed: the health read failed.' : 'Reading…') + '</p>';
    return;
  }
  const stale = state.healthOk === false
    ? '<p class="sheet-meta" data-tone="attention">Not confirmed: the last read failed, so this is the answer from '
      + escapeHtml(fmtClock(h.sampled_at)) + '.</p>'
    : '';
  const tone = TONE[h.verdict] || '';
  const head = '<div class="sheet-section">'
    + '<div class="sheet-row"><span class="sheet-row-label">Verdict</span>'
    + '<span class="sheet-row-value"' + (tone ? ' data-tone="' + tone + '"' : '') + ' data-health-verdict>'
    + escapeHtml(h.verdict) + '</span>' + infoButton('machine-health', 'About machine health') + '</div>'
    + '<p class="sheet-row-text"' + (tone ? ' data-tone="' + tone + '"' : '') + '>' + escapeHtml(h.reason) + '</p>'
    + (h.fix ? '<p class="sheet-meta">Suggested: ' + escapeHtml(h.fix) + '</p>' : '')
    + stale
    + '<p class="sheet-meta">Sampled ' + escapeHtml(h.sampled_at ? fmtClock(h.sampled_at) : 'not yet')
    + ' · every ' + Math.round(h.interval_s) + ' s</p></div>';

  const findings = (h.findings || []).filter(function (f) { return f.level !== 'ok'; });
  const findingsHtml = findings.length > 1
    ? section('Findings', pairs(findings.map(function (f) { return [f.level, f.reason, TONE[f.level] || '']; })))
    : '';

  const ports = h.ports || {};
  const holders = (ports.top_holders || []).slice(0, 3).map(function (p) {
    return p.name + ' ' + p.value;
  }).join(', ');
  const portRows = [['TCP', portLine(ports.tcp)], ['UDP', portLine(ports.udp)]];
  if (ports.tcp) portRows.push(['Time wait', String(ports.tcp.time_wait)]);
  if (holders) portRows.push(['Most held by', holders]);
  const portsHtml = section('Ephemeral ports', pairs(portRows));

  const events = h.port_events || [];
  const eventsHtml = section('Port exhaustion, last hour', events.length
    ? pairs(events.slice(0, 5).map(function (e) {
      return [fmtClock(e.ts), e.reason + ' (event ' + e.event_id + ')', e.event_id === 4227 ? 'attention' : 'danger'];
    }))
    : '<p class="sheet-meta">' + escapeHtml(h.samples && !notReadFor(h, 'port_events') ? 'None logged.' : notRead(h, 'port_events')) + '</p>');

  const drives = h.drives || [];
  const spaceHtml = section('Free space', drives.length
    ? pairs(drives.map(function (d) {
      const tight = (h.findings || []).find(function (f) { return f.metric === 'disk_free' && f.reason.indexOf(d.drive + ' ') === 0; });
      return [d.drive, d.free_gb + ' GB of ' + d.total_gb + ' GB (' + d.free_percent + '%)', tight ? TONE[tight.level] : ''];
    }))
    : '<p class="sheet-meta">' + escapeHtml(notRead(h, 'space')) + '</p>');

  const alerts = (h.alerts || []).slice().reverse().slice(0, 5);
  const alertsHtml = section('Alerts', alerts.length
    ? pairs(alerts.map(function (a) {
      const d = DELIVERY[a.delivery];
      const how = a.kind === 'cleared' ? 'cleared' : (d ? d.text : 'not recorded');
      const note = a.delivery_note ? ' (' + a.delivery_note + ')' : '';
      return [fmtClock(a.ts), a.reason + ' · ' + how + note, a.kind === 'cleared' ? '' : (d ? d.tone : '')];
    }))
    : '<p class="sheet-meta">No alert since the hub started.</p>');

  // Each part escapes its own text (escapeHtml in pairs, section and head); the rest is constant markup.
  const markup = [head, findingsHtml, portsHtml, eventsHtml, spaceHtml, alertsHtml].join('');
  body.innerHTML = markup;
}

export function wireHealth() {
  if (els.healthOpenBtn && els.healthSheet) {
    els.healthOpenBtn.addEventListener('click', function () {
      renderHealthSheet();
      if (!els.healthSheet.open) els.healthSheet.showModal();
      fetchHealth();
    });
  }
}
