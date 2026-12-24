/* Models tab (memory glance + rows).
 *
 * The tab answers "what is loaded and how much room is left": the memory
 * glance (models_memory.js: one meter per GPU and one for RAM) heads it, then
 * one shared row per model (rows.js on the vendored action-row). A row's face
 * carries an alive badge, a budgeted meta line (kind, port, footprint), at
 * most one exception chip (loading, adopted, mismatched, failed, unknown, on
 * demand) and one visible verb, Start or Stop. Every other action sits in the
 * row's trailing menu, whose header holds the startup policy and the roles the
 * model serves; Force stop is its last, danger item.
 *
 * Tapping a row opens the model's sheet on a phone, or fills the detail pane
 * beside the list on a wide window. Both render the same body: the full facts
 * (engine, process id, aliases, footprint, startup), the roles it serves, its
 * actions, then the log tail. The 5 s poll repaints only the facts, so an
 * open log tail survives it. A relaunch paints the last good list at once
 * (last_good.js), marked not confirmed until the live read lands.
 */

import { els, state, MODELS_ACTIVE_ONLY_KEY } from '../shared/state.js';
import { jsonApi, postJson, toast, escapeHtml, fmtGb, isAuthError } from '../shared/api.js';
import { icon } from '../_vendored/shell/icons/icons.js';
import { createRowMenu } from '../_vendored/controls/row-menu/row-menu.js';
import { confirmDialog } from '../shared/confirm_dialog.js';
import { row, chip, setHeadLine, defineInfo, isWide, onWideChange } from '../shared/rows.js';
import { roleLabel } from './roles_card.js';
import {
  servingState, isServing, servingChip, canStart, canStop, canForceStop, onDemandWord,
} from './serving_state.js';
import { fetchMemory, renderMemory, hostBodyHtml, HOST_ID, HOST_LABEL } from './models_memory.js';
import { LAST_GOOD_MODELS, saveLastGood, readLastGood } from '../shared/last_good.js';

defineInfo('models-about', 'Models and memory',
  '<p>One row per backend enabled in <code>config/models.yaml</code>. Each <code>llama-server</code> '
  + 'and <code>whisper-server</code> backend starts and stops on its own; an alias row shares '
  + 'another backend\u2019s process and only answers Ping.</p>'
  + '<p>Memory shows this computer\u2019s live GPU memory and RAM from the hub\u2019s resource '
  + 'reading. It is read when the tab opens and again after a Start or Stop. Tap a meter for '
  + 'what runs now, with each model\u2019s declared footprint, and what is not running.</p>');

let modelsLoaded = false;
// Set when a read fails after a good load, or while the list is a cached copy:
// the header line reads not confirmed.
let modelsStale = false;

// One controller for the whole list: at most one row's menu is open, and it
// reopens on its rebuilt kebab when the 5 s poll repaints the rows.
const rowMenu = createRowMenu();

export async function fetchModels() {
  try {
    const body = await jsonApi('/admin/api/models');
    saveLastGood(LAST_GOOD_MODELS, body);
    state.models = body.models || [];
    modelsLoaded = true;
    modelsStale = false;
  } catch (exc) {
    if (isAuthError(exc)) return;
    // Before any load the header stays "Reading models…"; after one, flag stale.
    if (modelsLoaded) modelsStale = true;
    else state.models = [];
  }
  renderModels();
}

// Relaunch: paint the last good list while the live read is in flight; a live read that answered first wins.
export function paintLastGoodModels() {
  const body = modelsLoaded ? null : readLastGood(LAST_GOOD_MODELS);
  if (!body) return;
  state.models = body.models || [];
  modelsLoaded = true;
  modelsStale = true;
  renderModels();
}

/* Roles (role → model), read on tab open so each model's detail and menu
 * name the roles it serves. Never polled. */
async function fetchRoles() {
  try {
    state.roles = await jsonApi('/admin/api/roles');
    renderModels();
  } catch (_) { /* roles stay unshown; the details still render without them */ }
}

/* Tab open: roles and the memory reading, each once. */
export function onModelsTabOpen() {
  fetchRoles();
  fetchMemory().then(function () { lastListHtml = ''; renderModels(); });
}

// A row counts as "active" if it's a controllable backend in any state but
// stopped, so a loading, failed or unknown row is never hidden.
function isActive(m) {
  return m.controllable && servingState(m) !== 'stopped';
}

function findModel(id) {
  return (state.models || []).find(function (m) { return m.id === id; });
}

// --------------------------------------------------------------- row facts
const KIND_GLYPH = { whisper: 'radio' };

/* Exceptions only, most urgent first (the tone map in rows.css). A running
 * model is the avatar's alive badge, never a chip; "stopped" and "eager" are
 * normal states and carry nothing. */
function exceptionChips(m) {
  const out = [];
  const serving = m.controllable ? servingChip(m) : null;
  if (serving) out.push(serving);
  if (m.startup === 'on_demand') out.push({ text: 'on demand' });
  return out;
}

/* Budgeted meta line: the kind, the port and the declared footprint. */
function metaText(m) {
  const bits = [m.backend];
  if (m.port) bits.push(':' + m.port);
  if (m.est_vram_mb) bits.push('~' + fmtGb(m.est_vram_mb));
  return bits.join(' · ');
}

/* Startup policy, in words: always on (eager, the quiet default) or on demand,
 * reading its live state honestly — loaded while the backend answers, the
 * state word while it loads, fails or is unknown, else idle (stopped by the
 * idle watchdog or never yet demanded). */
function startupLabel(m) {
  if (!m.startup) return '';
  if (m.startup !== 'on_demand') return 'Always on';
  const word = onDemandWord(m);
  if (word) return 'on demand · ' + word;
  return isServing(m) ? 'on demand · loaded' : 'on demand · idle';
}

function startupNote(m) {
  if (m.startup !== 'on_demand') return 'Autostarted and kept resident';
  return m.idle_unload_minutes
    ? 'Loads on first request; unloads after ' + m.idle_unload_minutes + ' min idle'
    : 'Loads on first request; stays up until stopped';
}

/* The full facts for the sheet / detail pane: everything the row face drops. */
function fullMetaPairs(m) {
  const pairs = [['Kind', m.backend]];
  // Engine and runtime identity for a non-default engine (Foundry Local): the
  // display name alone does not say which variant answers.
  if (m.runtime_model) pairs.push(['Runtime', m.engine + ' ' + m.runtime_model]);
  if (m.port) pairs.push(['Port', ':' + m.port]);
  if (m.controllable) pairs.push(['Status', servingState(m) + (m.reason ? ' — ' + m.reason : '')]);
  if (m.pid && canForceStop(m)) pairs.push(['Process', String(m.pid)]);
  if (m.aliases && m.aliases.length) pairs.push(['Aliases', m.aliases.join(', ')]);
  if (m.est_vram_mb) pairs.push(['Footprint', '~' + fmtGb(m.est_vram_mb)]);
  if (m.startup) pairs.push(['Startup', startupLabel(m) + ' — ' + startupNote(m)]);
  return pairs;
}

/* Roles this model serves, primary or as a fallback (GET /admin/api/roles). */
function rolesFor(m) {
  const roles = (state.roles && state.roles.roles) || {};
  const out = [];
  Object.keys(roles).forEach(function (key) {
    const r = roles[key] || {};
    if (r.model_id === m.id) out.push(roleLabel(key));
    else if ((r.fallback || []).indexOf(m.id) !== -1) out.push(roleLabel(key) + ' (fallback)');
  });
  return out;
}

/* The one visible verb (action-row): Stop while the hub's own process is
 * loading, serving or failed, else Start. A backend the hub did not start is
 * not its to stop gracefully, and an unknown port state is not a confirmed
 * stop, so Start stays disabled there and says why; Force stop is in the menu. */
function powerVerb(m) {
  if (!m.controllable) return null;
  const name = escapeHtml(m.display_name);
  if (canStop(m)) {
    return {
      attrs: ' data-act="stop" aria-label="Stop ' + name + '"', tip: 'Stop ' + m.display_name,
      track: 'model-stop', label: 'Stop', glyph: 'square', outline: true,
    };
  }
  const ok = canStart(m);
  const tip = ok ? 'Start ' + m.display_name
    : canForceStop(m) ? 'Another process holds the port — use Force stop in the menu'
      : 'State not confirmed — ' + (m.reason || servingState(m));
  return {
    attrs: ' data-act="start" aria-label="Start ' + name + '"',
    tip: tip, track: 'model-start', label: 'Start', glyph: 'play', disabled: !ok,
  };
}

// --------------------------------------------------------------- the menu
/* Menu items: Ping (disabled while nothing answers; an alias follows the
 * probe), the model log for a managed process, and Force stop of a process
 * the hub did not start, last, in danger. */
function menuItems(m) {
  const items = [{
    act: 'ping', glyph: 'signal', label: 'Ping', track: 'model-ping',
    disabled: m.controllable ? !isServing(m) : !m.reachable,
  }];
  if (m.controllable) items.push({ act: 'log', glyph: 'scroll-text', label: 'Model log', track: 'model-log' });
  if (m.controllable && canForceStop(m)) {
    items.push({ act: 'force-stop', glyph: 'skull', label: 'Force stop', danger: true, track: 'model-force-stop' });
  }
  return items;
}

/* The menu's one header line (the vendored row-menu takes plain text): the
 * startup policy, then the roles served. */
function menuHeader(m) {
  const parts = [];
  const startup = startupLabel(m);
  if (startup) parts.push(startup);
  const roles = rolesFor(m);
  if (roles.length) parts.push('Role: ' + roles.join(', '));
  return parts.join(' \u00b7 ');
}

/* The row's trailing kebab. The menu itself is the vendored row-menu, attached
 * after the rows are painted (attachRowMenus); `data-menu` is the menu's
 * content, so a change to it repaints the row and re-attaches. */
function menuHtml(m) {
  const items = menuItems(m);
  const sig = JSON.stringify([menuHeader(m), items.map(function (it) { return [it.act, !!it.disabled]; })]);
  return '<button type="button" class="icon-button row-kebab" data-menu="' + escapeHtml(sig) + '"'
    + ' data-track="model-menu" title="More actions" aria-label="More actions for ' + escapeHtml(m.display_name) + '">'
    + icon('ellipsis-vertical') + '</button>';
}

/* Hand each painted kebab to the vendored row-menu. A tap acts on the live
 * model, not the one the row was painted from. */
function attachRowMenus(root) {
  root.querySelectorAll('.model-row').forEach(function (li) {
    li.dataset.surface = 'models.row';
    const kebab = li.querySelector('.row-kebab');
    const m = findModel(li.dataset.id);
    if (!kebab || !m) return;
    const items = menuItems(m).map(function (it) {
      return {
        label: it.label,
        glyph: it.glyph,
        disabled: it.disabled,
        danger: it.danger,
        dataset: { act: it.act, track: it.track },
        onTap: function () {
          const live = findModel(li.dataset.id);
          if (live) handleAction(live, it.act);
        },
      };
    });
    const menu = rowMenu.attach(m.id, kebab, items, { header: menuHeader(m) });
    menu.dataset.surface = 'models.row-menu';
  });
  rowMenu.endRender();
}

// --------------------------------------------------------------- render
function modelRow(m) {
  const wide = isWide();
  const sel = state.modelsSelected;
  return row({
    cls: 'model-row',
    attrs: ' data-id="' + escapeHtml(m.id) + '"',
    glyph: KIND_GLYPH[m.backend] || 'cpu',
    badge: m.controllable && isServing(m) ? 'up' : null,
    title: m.display_name,
    chips: exceptionChips(m).slice(0, 1),
    meta: metaText(m),
    selected: wide && !!sel && sel.kind === 'model' && sel.id === m.id,
    mainAttrs: ' data-act="open" data-track="model-open"' + (wide ? '' : ' aria-haspopup="dialog"'),
    verb: powerVerb(m),
    trail: menuHtml(m),
  });
}

/* The header line: failed, mismatched or unconfirmed backends, else how many
 * are running. */
function renderHeadLine(models) {
  const el = els.modelsHeadLine;
  if (!modelsLoaded) { setHeadLine(el, [], 'Reading models…'); return; }
  const own = models.filter(function (m) { return m.controllable; });
  const count = function (name) {
    return own.filter(function (m) { return servingState(m) === name; }).length;
  };
  const parts = [];
  if (modelsStale) parts.push({ text: 'not confirmed', tone: 'attention' });
  if (count('failed')) parts.push({ text: count('failed') + ' failed', tone: 'danger' });
  if (count('mismatched')) parts.push({ text: count('mismatched') + ' mismatched', tone: 'attention' });
  if (count('unknown')) parts.push({ text: count('unknown') + ' not confirmed', tone: 'attention' });
  setHeadLine(el, parts, own.filter(isServing).length + ' running');
}

function renderScope() {
  if (!els.modelsScope) return;
  els.modelsScope.querySelectorAll('.segmented-item').forEach(function (b) {
    b.setAttribute('aria-pressed', String((b.dataset.scope === 'active') === state.modelsActiveOnly));
  });
}

let lastListHtml = '';

export function renderModels() {
  const root = els.modelsList;
  if (!root) return;
  const models = state.models || [];
  const visible = state.modelsActiveOnly ? models.filter(isActive) : models;
  renderHeadLine(models);
  renderScope();
  renderMemory();

  if (els.modelsEmpty) {
    els.modelsEmpty.hidden = !modelsLoaded || visible.length > 0;
    const msg = els.modelsEmpty.querySelector('.empty-state-message');
    if (msg) {
      msg.innerHTML = models.length === 0
        ? 'No models enabled for this host — check <code>config/models.yaml</code>.'
        : 'No active models right now — choose All to see every model.';
    }
  }

  ensureSelection(visible);
  // Repaint only when something changed, so the 5 s poll keeps focus where it
  // is; an open menu reopens on its row's new kebab (the vendored row-menu).
  const html = visible.map(modelRow).join('');
  if (html !== lastListHtml) {
    const focused = document.activeElement && root.contains(document.activeElement) ? document.activeElement : null;
    const holder = focused && focused.closest('.model-row');
    const focusKey = holder ? [holder.dataset.id,
      focused.classList.contains('row-kebab') ? 'kebab' : focused.dataset.act] : null;
    root.innerHTML = html;
    lastListHtml = html;
    attachRowMenus(root);
    if (focusKey) {
      const again = root.querySelector('.model-row[data-id="' + cssEscape(focusKey[0]) + '"] '
        + (focusKey[1] === 'kebab' ? '.row-kebab' : '[data-act="' + focusKey[1] + '"]'));
      if (again) again.focus();
    }
  }
  renderDetail();
  renderSheet();
}

// --------------------------------------------------------------- sheet / detail body
function actionButton(it) {
  return '<button type="button" class="button-tint" data-act="' + it.act + '" data-track="' + it.track + '"'
    + (it.disabled ? ' disabled' : '') + '>' + icon(it.glyph) + '<span>' + escapeHtml(it.label) + '</span></button>';
}

function modelInfoHtml(m) {
  const chips = exceptionChips(m);
  const pairs = fullMetaPairs(m);
  const roles = rolesFor(m);
  if (roles.length) pairs.push(['Roles', roles.join(', ')]);
  const items = menuItems(m).filter(function (it) { return !it.danger; });
  const force = m.controllable && canForceStop(m)
    ? '<div class="sheet-section sheet-danger"><button type="button" class="button-tint danger" data-track="model-force-stop" data-act="force-stop">'
      + icon('skull') + '<span>Force stop</span></button></div>'
    : '';
  return '<div class="sheet-section">'
    + (chips.length ? '<div class="sheet-chips">' + chips.map(function (c) { return chip(c.text, c.tone); }).join('') + '</div>' : '')
    + '<dl class="sheet-pairs">' + pairs.map(function (p) {
      return '<dt>' + escapeHtml(p[0]) + '</dt><dd>' + escapeHtml(p[1]) + '</dd>';
    }).join('') + '</dl></div>'
    + '<div class="sheet-section"><div class="sheet-buttons sheet-buttons--flow">' + items.map(actionButton).join('') + '</div></div>'
    + force;
}

/* One body per container: the facts repaint on every poll, the log tail below
 * them is left alone, so an open tail is not reset by the poll. */
function fillModelBody(container, m) {
  let body = container.querySelector(':scope > .model-body');
  if (!body || body.dataset.id !== m.id) {
    container.replaceChildren();
    body = document.createElement('div');
    body.className = 'model-body';
    body.dataset.id = m.id;
    body.innerHTML = '<div class="model-info"></div>'
      + '<div class="model-log sheet-section" data-surface="models.model-log" hidden></div>';
    container.appendChild(body);
  }
  body.querySelector('.model-info').innerHTML = modelInfoHtml(m);
  return body;
}

function fillHostBody(container) {
  container.innerHTML = hostBodyHtml();
}

/* On a wide window one detail is always showing: keep the open one, else the
 * first visible model. */
function ensureSelection(visible) {
  if (!isWide()) return;
  const sel = state.modelsSelected;
  if (sel && (sel.kind === 'host' || findModel(sel.id))) return;
  state.modelsSelected = visible.length ? { kind: 'model', id: visible[0].id } : null;
}

function renderDetail() {
  const pane = els.modelsDetail;
  if (!pane || !isWide()) return;
  const sel = state.modelsSelected;
  const m = sel && sel.kind === 'model' ? findModel(sel.id) : null;
  if (!sel || (sel.kind === 'model' && !m)) {
    pane.innerHTML = '<div class="empty-state"><svg class="icon empty-state-icon" aria-hidden="true"><use href="#i-boxes"></use></svg>'
      + '<p class="empty-state-message">Select a model.</p></div>';
    return;
  }
  let head = pane.querySelector(':scope > .wide-detail-head');
  let slot = pane.querySelector(':scope > .wide-detail-body');
  if (!head || !slot) {
    pane.replaceChildren();
    head = document.createElement('div');
    head.className = 'wide-detail-head';
    slot = document.createElement('div');
    slot.className = 'wide-detail-body';
    pane.appendChild(head);
    pane.appendChild(slot);
  }
  const verb = m ? powerVerb(m) : null;
  head.innerHTML = '<h2>' + escapeHtml(m ? m.display_name : HOST_LABEL) + '</h2>'
    + (verb ? '<button type="button" data-track="' + verb.track + '" class="' + (verb.outline ? 'button-surface' : 'button-tint') + '"'
      + verb.attrs + (verb.disabled ? ' disabled' : '') + ' title="' + escapeHtml(verb.tip) + '">'
      + icon(verb.glyph) + '<span>' + verb.label + '</span></button>' : '');
  head.dataset.id = m ? m.id : '';
  if (m) fillModelBody(slot, m);
  else fillHostBody(slot);
}

function renderSheet() {
  const dlg = els.modelSheet;
  if (!dlg || !dlg.open) return;
  const sel = state.modelsSelected;
  if (!sel) { dlg.close(); return; }
  if (sel.kind === 'model') {
    const m = findModel(sel.id);
    if (!m) { dlg.close(); return; }
    els.modelSheetTitle.textContent = m.display_name;
    fillModelBody(els.modelSheetBody, m);
  } else {
    els.modelSheetTitle.textContent = HOST_LABEL;
    fillHostBody(els.modelSheetBody);
  }
}

/* Open a model's or this computer's detail: the sheet on a phone, the detail
 * pane on a wide window. */
function openSelection(kind, id) {
  state.modelsSelected = { kind: kind, id: id };
  if (isWide()) {
    lastListHtml = '';
    renderModels();
    return;
  }
  if (!els.modelSheet.open) {
    els.modelSheetBody.replaceChildren();
    els.modelSheet.showModal();
  }
  renderSheet();
}

function bodyFor(m) {
  openSelection('model', m.id);
  const container = isWide() ? els.modelsDetail : els.modelSheetBody;
  return container && container.querySelector('.model-body');
}

// --------------------------------------------------------------- the log tail
async function showLog(m) {
  const body = bodyFor(m);
  if (!body) return;
  const box = body.querySelector('.model-log');
  box.hidden = false;
  box.innerHTML = '<div class="sheet-row"><span class="sheet-row-label">Log</span>'
    + '<span class="sheet-row-value"></span>'
    + '<button type="button" class="button-tint" data-track="model-log-refresh" data-act="log">' + icon('refresh-cw') + '<span>Refresh</span></button></div>'
    + '<pre class="model-log-tail">Reading…</pre>';
  const pre = box.querySelector('pre');
  try {
    const res = await jsonApi('/admin/api/models/' + encodeURIComponent(m.id) + '/log?limit=200');
    const lines = res.lines || [];
    pre.textContent = lines.length ? lines.join('\n') : 'No log yet — this backend has not started.';
    pre.scrollTop = pre.scrollHeight;
  } catch (exc) {
    if (isAuthError(exc)) return;
    pre.textContent = 'Could not read the log.';
  }
  box.scrollIntoView({ block: 'nearest' });
}

// --------------------------------------------------------------- actions
// Pauses after a Start / Stop / Force stop request:
//  - SETTLE: before re-reading the model list, so the backend's new state has
//    reached the hub (a spawn takes longer to show than a stop).
//  - MEMORY: before the memory re-read, long enough for the backend to take its
//    memory (a start loads the weights) or give it back (a stop).
const START_SETTLE_MS = 800;
const STOP_SETTLE_MS = 400;
const START_MEMORY_MS = 4000;
const STOP_MEMORY_MS = 1500;

/* The memory reading is not polled: it is read on tab open and once after a
 * Start / Stop / Force stop settles. */
function refreshMemorySoon(ms) {
  setTimeout(function () { fetchMemory().then(renderMemory); }, ms);
}

async function lifecycle(m, verb, okText, settleMs, memoryMs) {
  try {
    await postJson('/admin/api/models/' + encodeURIComponent(m.id) + '/' + verb, {});
    toast(okText, 'good');
    await sleep(settleMs);
    fetchModels();
    refreshMemorySoon(memoryMs);
  } catch (exc) { toast(String(exc.message || exc), 'error'); }
}

async function forceStopModel(m) {
  const ok = await confirmDialog({
    title: 'Force stop ' + m.display_name + '?',
    body: 'This kills whichever process holds port ' + m.port + ' (PID ' + (m.pid || '?') + '), even one the hub did not start.',
    confirmLabel: 'Force stop',
  });
  if (!ok) return;
  lifecycle(m, 'force-stop', 'Force-stopped ' + m.display_name, STOP_SETTLE_MS, STOP_MEMORY_MS);
}

async function pingModel(m) {
  try {
    const body = await postJson('/admin/api/models/' + encodeURIComponent(m.id) + '/ping', {});
    toast(m.display_name + ' · ' + body.status + ' · ' + body.latency_ms + ' ms', body.ok ? 'good' : 'error');
  } catch (exc) { toast(String(exc.message || exc), 'error'); }
}

function handleAction(m, act) {
  if (act === 'open') openSelection('model', m.id);
  else if (act === 'start') lifecycle(m, 'start', 'Starting ' + m.display_name + '…', START_SETTLE_MS, START_MEMORY_MS);
  else if (act === 'stop') lifecycle(m, 'stop', 'Stopped ' + m.display_name, STOP_SETTLE_MS, STOP_MEMORY_MS);
  else if (act === 'force-stop') forceStopModel(m);
  else if (act === 'ping') pingModel(m);
  else if (act === 'log') showLog(m);
}

function cssEscape(s) {
  return String(s).replace(/["\\]/g, '\\$&');
}

function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

// --------------------------------------------------------------- wiring
function onModelsClick(ev) {
  const btn = ev.target.closest('[data-act]');
  if (!btn || btn.disabled) return;
  const holder = btn.closest('.model-row, .model-body, .wide-detail-head');
  const id = holder && (holder.dataset.id || '');
  const m = id ? findModel(id) : null;
  if (!m) return;
  handleAction(m, btn.dataset.act);
}

export function wireModels() {
  try {
    const stored = localStorage.getItem(MODELS_ACTIVE_ONLY_KEY);
    if (stored !== null) state.modelsActiveOnly = stored === 'true';
  } catch (_) { /* private mode */ }
  renderScope();
  renderMemory();

  // A memory row opens this computer's running / loadable summary.
  if (els.modelsMemoryList) {
    els.modelsMemoryList.addEventListener('click', function (ev) {
      if (ev.target.closest('[data-host-id]')) openSelection('host', HOST_ID);
    });
  }
  [els.modelsList, els.modelsDetail, els.modelSheetBody].forEach(function (el) {
    if (el) el.addEventListener('click', onModelsClick);
  });
  if (els.modelSheetCloseBtn) {
    els.modelSheetCloseBtn.addEventListener('click', function () { els.modelSheet.close(); });
  }
  if (els.modelSheet) {
    els.modelSheet.addEventListener('close', function () { els.modelSheetBody.replaceChildren(); });
  }
  if (els.modelsScope) {
    els.modelsScope.addEventListener('click', function (ev) {
      const seg = ev.target.closest('.segmented-item');
      if (!seg) return;
      state.modelsActiveOnly = seg.dataset.scope === 'active';
      try {
        localStorage.setItem(MODELS_ACTIVE_ONLY_KEY, String(state.modelsActiveOnly));
      } catch (_) { /* private mode */ }
      renderModels();
    });
  }
  // Crossing the wide breakpoint swaps the sheet for the detail pane (or back).
  onWideChange(function (wide) {
    if (wide && els.modelSheet && els.modelSheet.open) els.modelSheet.close();
    lastListHtml = '';
    renderModels();
  });
}
