/* Models tab — per-backend .app-item row (canonical pattern).
 *
 * Process control only: start / stop / ping / force-stop. No per-model log
 * tailing — adopted backends have no captured stdout, and the central
 * Hub log tab already shows every request that flows through the hub.
 */

import { els, state, MODELS_ACTIVE_ONLY_KEY } from './state.js';
import { jsonApi, postJson, toast, escapeHtml, fmtGb } from './api.js';
import { renderHeadStatus } from './_vendored/home-head/home-head.js';
import { icon } from './_vendored/icons/icons.js';
import { confirmDialog } from './confirm_dialog.js';
import {
  servingState, isServing, servingBadge, canStart, canStop, canForceStop, onDemandWord,
} from './serving_state.js';

export async function fetchModels() {
  try {
    const body = await jsonApi('/admin/api/models');
    state.models = body.models || [];
    renderModels();
    renderHeadLine();
  } catch (exc) {
    if (String(exc.message) === 'auth required') return;
    renderHeadStatus(els.modelsHeadLine, [{ text: 'Not confirmed', tone: 'attention' }]);
  }
}

/* The header line: failed, mismatched or unconfirmed backends, else how many are running. */
function renderHeadLine() {
  const own = state.models.filter(function (m) { return m.controllable; });
  const count = function (name) {
    return own.filter(function (m) { return servingState(m) === name; }).length;
  };
  const parts = [];
  if (count('failed')) parts.push({ text: count('failed') + ' failed', tone: 'danger' });
  if (count('mismatched')) parts.push({ text: count('mismatched') + ' mismatched', tone: 'attention' });
  if (count('unknown')) parts.push({ text: count('unknown') + ' not confirmed', tone: 'attention' });
  renderHeadStatus(els.modelsHeadLine, parts, own.filter(isServing).length + ' running');
}

// A row counts as "active" if it's a controllable backend in any state but
// stopped, so a loading, failed or unknown tile is never hidden.
function isActive(m) {
  return m.controllable && servingState(m) !== 'stopped';
}

function renderModels() {
  const root = els.modelsList;
  if (!root) return;
  const models = state.models || [];
  const visible = state.modelsActiveOnly ? models.filter(isActive) : models;

  if (els.modelsEmpty) {
    els.modelsEmpty.hidden = visible.length > 0;
    const msg = els.modelsEmpty.querySelector('.empty-state-message');
    if (msg) {
      msg.innerHTML = models.length === 0
        ? 'No models enabled for this host — check <code>config/models.yaml</code>.'
        : 'No active models right now — turn off “Active only” to see the full list.';
    }
  }

  // Diff-update so the row identity survives the 5 s poll. Reusing the
  // existing <li> per model id avoids the DOM churn (and any focus /
  // selection loss) of a full innerHTML rebuild.
  const existing = {};
  Array.prototype.forEach.call(root.children, function (node) {
    if (node.classList && node.classList.contains('app-item') && node.dataset.id) {
      existing[node.dataset.id] = node;
    }
  });

  const frag = document.createDocumentFragment();
  visible.forEach(function (m) {
    const prev = existing[m.id];
    if (prev) {
      fillItem(prev, m);
      frag.appendChild(prev);
    } else {
      frag.appendChild(buildItem(m));
    }
  });
  root.replaceChildren(frag);
}

function buildItem(m) {
  const li = document.createElement('li');
  li.className = 'app-item';
  li.dataset.id = m.id;
  li.dataset.surface = 'models.row';
  fillItem(li, m);
  return li;
}

function fillItem(li, m) {
  const forceStoppable = m.controllable && canForceStop(m);
  // A virtual alias has no process of its own, so its Ping follows the probe.
  const canPing = m.controllable ? isServing(m) : !!m.reachable;

  // Rebuild the .app-main block in place rather than wiping the whole <li>.
  let main = li.querySelector(':scope > .app-main');
  if (main) {
    main.replaceChildren();
  } else {
    main = document.createElement('div');
    main.className = 'app-main';
  }

  const titleRow = document.createElement('div');
  titleRow.className = 'app-title-row';
  // The badge lives OUTSIDE .app-title: that span ellipsises long display
  // names (whisper-large-v3-turbo, qwen3.5-4b), and a pill nested
  // inside it gets pushed past the clip boundary and vanishes. As a sibling
  // in the title row it is never clipped. PID/host details moved to the
  // meta line — as title-row extras they crushed the name on phones.
  titleRow.innerHTML =
    '<span class="app-title"><span class="app-name">' + escapeHtml(m.display_name) + '</span></span>' + badge(m);

  const icons = document.createElement('div');
  icons.className = 'app-icons';
  const buttons = [];
  if (m.controllable) {
    buttons.push({ act: 'start', glyph: icon('play'), label: 'Start', disabled: !canStart(m) });
    buttons.push({ act: 'stop',  glyph: icon('square'), label: 'Stop',  disabled: !canStop(m), danger: true });
  }
  buttons.push({
    act: 'ping', glyph: icon('signal'), label: 'Ping',
    disabled: !canPing,
  });
  if (forceStoppable) {
    buttons.push({ act: 'force-stop', glyph: icon('skull'), label: 'Force stop', danger: true });
  }
  buttons.forEach(function (b) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'icon-btn' + (b.danger ? ' danger' : '');
    btn.dataset.act = b.act;
    if (b.act === 'start') btn.setAttribute('data-track', 'model-start');
    else if (b.act === 'stop') btn.setAttribute('data-track', 'model-stop');
    else if (b.act === 'ping') btn.setAttribute('data-track', 'model-ping');
    else btn.setAttribute('data-track', 'model-force-stop');
    btn.disabled = !!b.disabled;
    btn.title = b.label;
    btn.setAttribute('aria-label', b.label);
    btn.innerHTML = b.glyph;
    btn.addEventListener('click', function () { handleAction(m, b.act); });
    icons.appendChild(btn);
  });
  titleRow.appendChild(icons);
  main.appendChild(titleRow);

  const meta = document.createElement('div');
  meta.className = 'app-meta';
  // The PID Force stop would kill lives here with the port: in the title row they
  // wrapped the tile to two title lines and squeezed the name to nothing
  // on a phone.
  meta.textContent =
    m.backend +
    // Engine and runtime identity for a non-default engine (Foundry Local):
    // the display name alone does not say which variant answers.
    (m.runtime_model ? ' · ' + m.engine + ' ' + m.runtime_model : '') +
    (m.port ? ' · :' + m.port : '') +
    (m.pid && forceStoppable ? ' · PID ' + m.pid : '') +
    // Why a tile reads mismatched, failed or unknown (exit code, missed deadline, failed
    // port lookup): visible without hovering, which phones can't do.
    (m.controllable && m.reason ? ' · ' + m.reason : '') +
    (m.aliases && m.aliases.length ? ' · ' + m.aliases.join(', ') : '') +
    // Model footprint — the registry's static est_vram_mb as a
    // meta-line suffix. Truthy-only: a row that declares no footprint (0 or
    // absent) shows nothing.
    (m.est_vram_mb ? ' · ~' + fmtGb(m.est_vram_mb) : '');
  main.appendChild(meta);

  // Startup-policy line — the eager / on-demand badge under the runtime
  // meta (the lite remnant of the upstream placement card).
  const startupLine = buildStartupLine(m);
  if (startupLine) main.appendChild(startupLine);

  if (main.parentNode !== li) li.appendChild(main);
}

/* Startup-policy line — just the eager / on-demand badge (the lite remnant
 * of the placement card; host chains and the placement editor are not part
 * of this fork). A row without a `startup` field gets nothing. */
function buildStartupLine(m) {
  if (!m.startup) return null;
  const wrap = document.createElement('div');
  wrap.className = 'placement';
  const line = document.createElement('div');
  line.className = 'placement-line';
  line.appendChild(startupBadge(m));
  wrap.appendChild(line);
  return wrap;
}

/* Startup policy badge: `eager` is the quiet default; an on-demand row reads
 * its live state honestly — "loaded" while the backend answers, else
 * "idle-unloaded" (stopped by the idle watchdog or never yet demanded). */
function startupBadge(m) {
  const el = document.createElement('span');
  if (m.startup === 'on_demand') {
    const idleNote = m.idle_unload_minutes
      ? 'Loads on first request; unloads after ' + m.idle_unload_minutes + ' min idle'
      : 'Loads on first request; stays up until stopped';
    const word = onDemandWord(m);
    if (word) {
      el.className = 'badge' + (word === 'failed' ? ' danger' : ' warn');
      el.textContent = 'on-demand · ' + word;
    } else if (isServing(m)) {
      el.className = 'badge good';
      el.textContent = 'on-demand · loaded';
    } else {
      el.className = 'badge';
      el.textContent = 'on-demand · idle-unloaded';
    }
    el.title = idleNote;
  } else {
    el.className = 'badge';
    el.textContent = 'eager';
    el.title = 'Always-on: autostarted and kept resident';
  }
  return el;
}

function badge(m) {
  if (!m.controllable) return ' <span class="badge">' + escapeHtml(m.backend) + '</span>';
  const b = servingBadge(m);
  return ' <span class="badge' + (b.tone ? ' ' + b.tone : '') + '"' +
    (b.title ? ' title="' + escapeHtml(b.title) + '"' : '') + '>' + b.text + '</span>';
}

async function handleAction(m, act) {
  if (act === 'start') {
    try {
      await postJson('/admin/api/models/' + encodeURIComponent(m.id) + '/start', {});
      toast('Starting ' + m.display_name + '…', 'good');
      await sleep(800);
      fetchModels();
    } catch (exc) { toast(String(exc.message || exc), 'error'); }
  } else if (act === 'stop') {
    try {
      await postJson('/admin/api/models/' + encodeURIComponent(m.id) + '/stop', {});
      toast('Stopped ' + m.display_name, 'good');
      await sleep(400);
      fetchModels();
    } catch (exc) { toast(String(exc.message || exc), 'error'); }
  } else if (act === 'force-stop') {
    const ok = await confirmDialog({
      title: 'Force stop ' + m.display_name + '?',
      body: 'This kills whichever process holds port ' + m.port + ' (PID ' + (m.pid || '?') + '), even one the hub did not start.',
      confirmLabel: 'Force stop',
    });
    if (!ok) return;
    try {
      await postJson('/admin/api/models/' + encodeURIComponent(m.id) + '/force-stop', {});
      toast('Force-stopped ' + m.display_name, 'good');
      await sleep(400);
      fetchModels();
    } catch (exc) { toast(String(exc.message || exc), 'error'); }
  } else if (act === 'ping') {
    try {
      const body = await postJson('/admin/api/models/' + encodeURIComponent(m.id) + '/ping', {});
      toast(m.display_name + ' · ' + body.status + ' · ' + body.latency_ms + ' ms', body.ok ? 'good' : 'error');
    } catch (exc) { toast(String(exc.message || exc), 'error'); }
  }
}

/* escapeHtml lives in api.js — one shared definition. */

function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

// "Active only" toggle — lives in the card's own collapse-summary header
// as an .icon-header-btn, same recipe as the Hub card's theme/restart
// buttons, with the toggled-on state borrowed from .app-item .icon-btn.active.
// Persisted in localStorage so the choice survives a reload.
function renderActiveToggle() {
  const btn = els.modelsActiveToggle;
  if (!btn) return;
  btn.classList.toggle('active', state.modelsActiveOnly);
  btn.setAttribute('aria-pressed', state.modelsActiveOnly ? 'true' : 'false');
  btn.title = state.modelsActiveOnly
    ? 'Showing active only — click to show all'
    : 'Showing all — click to show active only';
  btn.setAttribute('aria-label', btn.title);
}

export function wireModels() {
  try {
    const stored = localStorage.getItem(MODELS_ACTIVE_ONLY_KEY);
    if (stored !== null) state.modelsActiveOnly = stored === 'true';
  } catch (_) { /* private mode */ }
  renderActiveToggle();

  if (els.modelsActiveToggle) {
    els.modelsActiveToggle.addEventListener('click', function (ev) {
      // The button lives inside <summary> — without this, clicking it
      // also fires the <details> element's native open/close toggle.
      ev.preventDefault();
      ev.stopPropagation();
      state.modelsActiveOnly = !state.modelsActiveOnly;
      try {
        localStorage.setItem(MODELS_ACTIVE_ONLY_KEY, String(state.modelsActiveOnly));
      } catch (_) { /* private mode */ }
      renderActiveToggle();
      renderModels();
    });
  }
}
