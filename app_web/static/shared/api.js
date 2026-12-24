/* HTTP + SSE helpers, bearer-token plumbing, sign-in, toast. */

import { els, TOKEN_KEY } from './state.js';
import { requestSignIn } from '../_vendored/access/sign-in/sign-in.js';
import { clearLastGood } from './last_good.js';

// --------------------------------------------------------------- tokens
// A link handed to another device carries the token in the URL fragment, which
// a browser never sends to a server, a log or a Referer header; it is stripped
// from the address bar as soon as it is read.
export function tokenFromUrl() {
  const frag = new URLSearchParams(window.location.hash.slice(1));
  const t = (frag.get('token') || '').trim();
  if (!t) return null;
  frag.delete('token');
  const rest = frag.toString();
  window.history.replaceState(
    {}, '', window.location.pathname + window.location.search + (rest ? '#' + rest : ''));
  return t;
}

export function readToken() { return localStorage.getItem(TOKEN_KEY) || ''; }
export function writeToken(t) { if (t) localStorage.setItem(TOKEN_KEY, t); }
export function clearToken() { localStorage.removeItem(TOKEN_KEY); }

// --------------------------------------------------------------- fetch
export async function api(path, opts) {
  opts = opts || {};
  const headers = new Headers(opts.headers || {});
  const token = readToken();
  if (token) headers.set('Authorization', 'Bearer ' + token);
  const res = await fetch(path, Object.assign({}, opts, { headers }));
  if (res.status === 401) {
    clearLastGood();
    showLogin();
    throw new Error('auth required');
  }
  return res;
}

/* A read refused for want of sign-in: the sign-in sheet is already open, so
 * the caller shows nothing of its own. */
export function isAuthError(exc) { return String(exc && exc.message) === 'auth required'; }

export async function jsonApi(path, opts) {
  const res = await api(path, opts);
  let body = null;
  try { body = await res.json(); } catch (_) { body = null; }
  if (!res.ok) {
    const detail = (body && body.detail) || ('HTTP ' + res.status);
    const err = new Error(detail);
    err.status = res.status;
    err.body = body;
    throw err;
  }
  return body;
}

// JSON POST that answers {status, body} instead of throwing on a refusal: the vendored
// restart sheet, startup toast and Settings switch read the status themselves.
export async function postStatus(url, payload) {
  let res;
  try {
    res = await api(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
  } catch (exc) {
    if (exc && exc.message === 'auth required') return { status: 401, body: null };
    throw exc;
  }
  let data = null;
  try { data = await res.json(); } catch (_) { data = null; }
  return { status: res.status, body: data };
}

// JSON POST helper.
export function postJson(path, payload) {
  return jsonApi(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload || {}),
  });
}

// JSON PUT helper.
export function putJson(path, payload) {
  return jsonApi(path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload || {}),
  });
}

// --------------------------------------------------------------- SSE
// EventSource cannot set a header, so a stream is a fetch that carries the
// bearer token in ``Authorization`` and parses the event-stream frames itself;
// the token never rides in a URL. A dropped stream reconnects after a pause
// (the server replays its seed). A 401 opens the sign-in sheet and stops: the
// sign-in handler starts the streams again. Returns ``{close()}``.
// ``retry:`` from the server overrides this, as it does for an EventSource.
const STREAM_RETRY_MS = 3000;

function sseField(frame, name) {
  const hit = frame.split('\n').filter(function (l) { return l.startsWith(name + ':'); });
  return hit.length ? hit[hit.length - 1].slice(name.length + 1).trim() : null;
}

function sseData(frame) {
  const lines = frame.split('\n').filter(function (l) { return l.startsWith('data:'); });
  if (!lines.length) return null;
  return lines.map(function (l) { return l.slice(5).trimStart(); }).join('\n');
}

export function eventStream(path, handlers) {
  const ctl = new AbortController();
  const onMessage = handlers && handlers.message;
  const onError = handlers && handlers.error;
  let retryMs = STREAM_RETRY_MS;

  async function pump() {
    const headers = new Headers({ Accept: 'text/event-stream' });
    const token = readToken();
    if (token) headers.set('Authorization', 'Bearer ' + token);
    const res = await fetch(path, { headers, signal: ctl.signal });
    if (res.status === 401) { showLogin(); return false; }
    if (!res.ok || !res.body) throw new Error('stream ' + res.status);
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buf = '';
    for (;;) {
      const chunk = await reader.read();
      if (chunk.done) return true;
      buf = (buf + decoder.decode(chunk.value, { stream: true })).split('\r\n').join('\n');
      let end;
      while ((end = buf.indexOf('\n\n')) !== -1) {
        const frame = buf.slice(0, end);
        const retryText = sseField(frame, 'retry');
        if (retryText !== null && Number(retryText) >= 0) retryMs = Number(retryText);
        const raw = sseData(frame);
        buf = buf.slice(end + 2);
        if (raw === null || !onMessage) continue;
        let data = raw;
        try { data = JSON.parse(raw); } catch (_) { /* keep raw */ }
        onMessage(data);
      }
    }
  }

  (async function loop() {
    while (!ctl.signal.aborted) {
      try {
        if (!(await pump())) return;
      } catch (err) {
        if (ctl.signal.aborted) return;
        if (onError) onError(err);
      }
      await new Promise(function (r) { setTimeout(r, retryMs); });
    }
  })();

  return { close: function () { ctl.abort(); } };
}

// --------------------------------------------------------------- sign-in
// Called from every 401. The sheet hands every caller the same promise while
// it is open, so the follow-up runs once per sign-in, not once per 401.
let onSignedIn = null;
let signInOpen = false;

export function showLogin() {
  if (signInOpen) return;
  signInOpen = true;
  requestSignIn({
    endpoint: '/admin/api/login',
    hint: 'This hub is locked. Enter the configured password.',
    onToken: writeToken,
  }).then(function () {
    signInOpen = false;
    if (onSignedIn) onSignedIn();
  }, function (exc) {
    signInOpen = false;
    console.warn('sign-in failed to open', exc);
  });
}

// Boot hook called from main.js — keeps this module independent of the
// boot sequence.
export function setSignInHandler(onLoginSuccess) {
  onSignedIn = onLoginSuccess;
}

// --------------------------------------------------------------- toast
// The fleet's vendored toast; only 'error' tints, every other kind renders neutral.
export { showToast as toast } from '../_vendored/surfaces/toast/toast.js';

// --------------------------------------------------------------- fmt
/* Shared across hub.js / models.js — one definition instead of copies
 * that would drift. */
export function escapeHtml(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]);
  });
}

/* Plain-text label for a request record's model: the requested name, then the
 * model that actually served it when the hub resolved one to another (a role
 * or a fallback). The Hub activity rows and request sheet escape it. */
export function modelLabelText(rec, fallback) {
  const requested = (rec && rec.model) || '';
  const served = (rec && rec.served_model) || '';
  let out = requested || fallback || '';
  if (served && served !== requested) out += ', served by ' + served;
  return out;
}

/* Trim the vendor prefix off an nvidia-smi GPU name ("NVIDIA GeForce RTX
 * 4080" -> "RTX 4080") — used by the Hub sparkline labels, same
 * sibling-dedup pattern as escapeHtml. */
export function shortGpu(name) {
  if (!name) return '';
  return name.replace('NVIDIA ', '').replace('GeForce ', '').trim();
}

/* HH:MM:SS from a unix-seconds timestamp; '' when absent (append a
 * placeholder at the call site where one is wanted). */
export function fmtClock(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  return d.toTimeString().slice(0, 8);
}

/* Compact token count — 1.2k / 3.4M (used by the Hub counters). */
export function fmtTok(n) {
  if (!n) return '—';
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1) + 'M';
  if (n >= 1_000) return (n / 1_000).toFixed(1) + 'k';
  return String(n);
}

/* Latency in seconds — two decimals under 1s, one above ("0.35s", "12.4s"),
 * so the p50/p95 columns stay narrow on a phone. */
export function fmtSecs(ms) {
  const n = Number(ms) || 0;
  return (n / 1000).toFixed(n < 995 ? 2 : 1) + 's';
}

/* A duration in its largest units: "42s", "7m", "3h 12m", or with `days`
 * "2d 4h". `empty` stands in for a missing or negative value. */
export function fmtDuration(seconds, { days = false, empty = '—' } = {}) {
  if (!Number.isFinite(seconds) || seconds < 0) return empty;
  const s = Math.floor(seconds);
  if (s < 60) return s + 's';
  const m = Math.floor(s / 60);
  if (m < 60) return m + 'm';
  const h = Math.floor(m / 60);
  if (days && h >= 24) {
    const remH = h % 24;
    return Math.floor(h / 24) + 'd' + (remH ? ' ' + remH + 'h' : '');
  }
  const remM = m % 60;
  return h + 'h' + (remM ? ' ' + remM + 'm' : '');
}

/* Client-side row filter for a rendered list (design.md action-row: a list over
 * 12 rows gets a filter). Hides the rows whose text lacks the query; call it
 * after every re-render and from the input's own `input` event. */
export function applyListFilter(input, list) {
  if (!input || !list) return;
  const q = input.value.trim().toLowerCase();
  list.querySelectorAll(':scope > li').forEach(function (li) {
    li.hidden = !!q && !li.textContent.toLowerCase().includes(q);
  });
}

/* One "in / out" token cell — merges the former In tok / Out tok columns. */
export function tokPair(inTok, outTok) {
  if (!inTok && !outTok) return '—';
  const one = function (n) { return n ? fmtTok(n) : '0'; };
  return one(inTok) + ' / ' + one(outTok);
}

/* Fill a per-backend counter table's <tbody>: one empty-state row, else one
 * row per record with the same Backend/Model · Req · Err · p50 · p95 ·
 * I/O-tok cells. No-op when the table (or its tbody) isn't in the
 * DOM. */
export function renderCounterTable(table, rows) {
  if (!table) return;
  const tbody = table.querySelector('tbody');
  if (!tbody) return;
  const list = rows || [];
  tbody.innerHTML = '';
  if (!list.length) {
    const tr = document.createElement('tr');
    tr.innerHTML = '<td colspan="6" class="muted small">No requests yet.</td>';
    tbody.appendChild(tr);
    return;
  }
  list.forEach(function (r) {
    const tr = document.createElement('tr');
    tr.innerHTML =
      '<td class="td-trunc" title="' + escapeHtml(r.key) + '">' + escapeHtml(r.key) + '</td>' +
      '<td>' + r.requests + '</td>' +
      '<td>' + r.errors + '</td>' +
      '<td>' + fmtSecs(r.p50_ms) + '</td>' +
      '<td>' + fmtSecs(r.p95_ms) + '</td>' +
      '<td>' + tokPair(r.in_tok, r.out_tok) + '</td>';
    tbody.appendChild(tr);
  });
}

/* MB (VRAM/RAM figure) -> compact "X.X GB" label, unit baked in — one
 * definition instead of being defined verbatim in multiple tabs. */
export function fmtGb(mb) {
  return (Number(mb || 0) / 1024).toFixed(1) + ' GB';
}
