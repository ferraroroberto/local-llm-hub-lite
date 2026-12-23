/* Models tab — the memory glance and this computer's summary.
 *
 * Over GET /admin/api/hub/stats, the hub's resource sampler: one row per GPU
 * with its live memory, and one for RAM, each with a meter. A read that has not
 * landed yet, or failed, reads "not confirmed", never an empty meter that would
 * look like free memory; the rows are drawn at first paint so the card does not
 * change size when the read lands.
 *
 * The read is not polled: models.js asks for it on tab open and once after a
 * Start / Stop settles, long enough for the backend to take or give back its
 * memory. Tapping a row opens this computer's summary (hostBodyHtml): the
 * figures, the models running now with their estimated footprint, and the
 * models not running now.
 */

import { state, els } from '../shared/state.js';
import { jsonApi, escapeHtml, fmtGb, shortGpu, isAuthError } from '../shared/api.js';
import { row } from '../shared/rows.js';
import { isServing } from './serving_state.js';

/* The one machine: the memory rows and the summary are keyed by this id. */
export const HOST_ID = 'this';
export const HOST_LABEL = 'This computer';

export async function fetchMemory() {
  try {
    state.memory = await jsonApi('/admin/api/hub/stats');
    state.memoryState = 'ready';
    state.memoryUpdated = Date.now();
  } catch (exc) {
    if (isAuthError(exc)) return;
    // Good data from an earlier read → stale (keep + label it), else error.
    state.memoryState = state.memory ? 'stale' : 'error';
  }
}

// ------------------------------------------------------------------ the meter
/* The figures each row shows: one per GPU, then RAM. Before a read there are
 * none, so the glance draws one GPU and one RAM placeholder. */
function figures() {
  const m = state.memory;
  if (!m) return [{ key: 'gpu0', label: 'GPU' }, { key: 'ram', label: 'RAM' }];
  const out = (m.gpus || []).map(function (g, i) {
    const known = g.used_mb != null && g.total_mb;
    return {
      key: 'gpu' + i, label: 'GPU' + (g.name ? ' · ' + shortGpu(g.name) : ''), glyph: 'cpu',
      used: known ? g.used_mb / 1024 : null, total: known ? g.total_mb / 1024 : null,
    };
  });
  const ram = m.ram || {};
  out.push({
    key: 'ram', label: 'RAM', glyph: 'hard-drive',
    used: ram.used_gb != null ? Number(ram.used_gb) : null,
    total: ram.total_gb ? Number(ram.total_gb) : null,
  });
  return out;
}

function meterLevel(pct) {
  if (pct >= 90) return 'high';
  if (pct >= 75) return 'warn';
  return 'ok';
}

function confirmed(fig) {
  return (state.memoryState === 'ready' || state.memoryState === 'stale')
    && fig.used != null && !!fig.total;
}

function meterHtml(fig) {
  if (!confirmed(fig)) return '<span class="action-row-trail memory-meter is-unknown">not confirmed</span>';
  const pct = Math.max(0, Math.min(100, (fig.used / fig.total) * 100));
  return '<span class="action-row-trail memory-meter" data-level="' + meterLevel(pct) + '">'
    + '<span class="meter-track" aria-hidden="true"><span class="meter-fill" style="width:' + pct.toFixed(0) + '%"></span></span>'
    + '<span class="meter-pct">' + Math.round(pct) + '%</span></span>';
}

function figureText(fig) {
  if (!confirmed(fig)) return 'Not confirmed';
  return fig.used.toFixed(1) + ' / ' + fig.total.toFixed(1) + ' GB';
}

/* The models serving now, and the sum of their declared footprints. */
function runningModels() {
  return (state.models || []).filter(function (m) { return m.controllable && isServing(m); });
}

function footprintMb(models) {
  return models.reduce(function (sum, m) { return sum + (m.est_vram_mb || 0); }, 0);
}

function memoryRow(fig) {
  return row({
    cls: 'memory-row',
    attrs: ' data-host-id="' + HOST_ID + '"',
    glyph: fig.glyph || (fig.key === 'ram' ? 'hard-drive' : 'cpu'),
    title: fig.label,
    lead: figureText(fig),
    mainAttrs: ' data-host-id="' + HOST_ID + '" data-track="models-memory-row" aria-haspopup="dialog"',
    trail: meterHtml(fig),
  });
}

export function renderMemory() {
  const list = els.modelsMemoryList;
  if (!list) return;
  list.innerHTML = figures().map(memoryRow).join('');
  const note = els.modelsMemoryNote;
  if (!note) return;
  if (state.memoryState === 'stale' && state.memoryUpdated) {
    const t = new Date(state.memoryUpdated);
    note.textContent = 'Last updated ' + String(t.getHours()).padStart(2, '0') + ':'
      + String(t.getMinutes()).padStart(2, '0') + ' · live data unavailable';
    note.hidden = false;
  } else if (state.memoryState === 'error') {
    note.textContent = 'Memory not confirmed — the hub’s resource reading could not be read.';
    note.hidden = false;
  } else {
    note.hidden = true;
  }
}

// ---------------------------------------------------------- this computer's summary
/* A model in the summary: the shared row, opening that model's detail. */
function summaryRow(m) {
  return row({
    cls: 'model-row',
    attrs: ' data-id="' + escapeHtml(m.id) + '"',
    title: m.display_name,
    meta: m.backend,
    lead: m.est_vram_mb ? '~' + fmtGb(m.est_vram_mb) : '',
    mainAttrs: ' data-act="open"',
  });
}

export function hostBodyHtml() {
  const running = runningModels();
  const loadable = (state.models || []).filter(function (m) {
    return m.controllable && !isServing(m);
  });
  const pairs = figures().map(function (fig) { return [fig.label, figureText(fig)]; });
  const est = footprintMb(running);
  if (est) pairs.push(['Running models', '~' + fmtGb(est) + ' declared']);
  const list = function (label, models, empty) {
    return '<div class="sheet-section"><p class="sheet-label">' + label + '</p>'
      + (models.length
        ? '<ul class="action-rows">' + models.map(summaryRow).join('') + '</ul>'
        : '<p class="muted">' + empty + '</p>')
      + '</div>';
  };
  return '<div class="host-body" data-surface="models.host-summary">'
    + '<div class="sheet-section"><dl class="sheet-pairs">' + pairs.map(function (p) {
      return '<dt>' + escapeHtml(p[0]) + '</dt><dd>' + escapeHtml(p[1]) + '</dd>';
    }).join('') + '</dl></div>'
    + list('Running now', running, 'Nothing is running.')
    + list('Not running', loadable, 'Every model is running.')
    + '</div>';
}
