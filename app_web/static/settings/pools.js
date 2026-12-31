/* Settings › Performance — "Worker pools": the size of each of the five thread
 * pools blocking work runs on.
 *
 * Thin view over GET/PUT /admin/api/worker-pools. The hub builds the pools when
 * it starts, so a saved size applies at the next restart; the sheet says so,
 * and says it again while a saved size differs from the running one. The
 * server refuses an out-of-range value and its reason is shown as-is.
 */

import { els, state } from '../shared/state.js';
import { jsonApi, putJson, toast } from '../shared/api.js';
import { bindNumberRow, showNumberRow } from '../_vendored/controls/row-control/number-row.js';
import { icon } from '../_vendored/shell/icons/icons.js';

export async function fetchWorkerPools() {
  try {
    state.workerPools = await jsonApi('/admin/api/worker-pools');
    renderPools();
  } catch (_) {
    if (els.poolsSummary) els.poolsSummary.textContent = 'not confirmed';
  }
}

function renderPools() {
  const data = state.workerPools;
  if (!els.poolsList || !data) return;
  els.poolsList.replaceChildren(...data.pools.map(function (p) { return buildRow(p, data); }));
  renderStatus();
}

function renderStatus() {
  const data = state.workerPools;
  if (!data) return;
  const custom = data.pools.filter(function (p) { return p.size !== p.default; }).length;
  if (els.poolsSummary) els.poolsSummary.textContent = custom ? custom + ' changed' : 'Defaults';
  if (els.poolsPending) els.poolsPending.hidden = !data.restart_pending;
}

function span(className, text) {
  const el = document.createElement('span');
  el.className = className;
  el.textContent = text || '';
  return el;
}

/* One row-control number row (controls/row-control), saved when it is left. */
function buildRow(p, data) {
  const row = document.createElement('label');
  row.className = 'settings-row row-control pool-row';

  const text = span('settings-row-text');
  text.append(
    span('settings-row-label', p.label),
    span('settings-row-hint', p.description + ' Default ' + p.default + '.'),
  );

  const input = document.createElement('input');
  input.type = 'text';
  input.inputMode = 'numeric';
  input.pattern = '[0-9]*';
  input.className = 'settings-row-input';
  input.id = 'poolSize-' + p.id;
  input.dataset.min = data.min;
  input.dataset.max = data.max;
  input.dataset.track = 'pool-size';
  const error = span('row-control-error');
  error.id = input.id + '-error';
  error.setAttribute('role', 'alert');
  error.hidden = true;
  input.setAttribute('aria-describedby', error.id);
  input.value = p.size;
  bindNumberRow(input, function (size) { save(p.id, size, input); });

  const number = span('settings-row-number');
  number.append(input);
  row.append(text, number);
  row.insertAdjacentHTML('beforeend', icon('pencil', 'settings-row-chevron'));
  row.append(error);
  return row;
}

// Only the summary and the pending note are redrawn: rebuilding the rows would
// drop the focus of the field the person has moved on to.
async function save(id, size, input) {
  const before = state.workerPools.pools.find(function (p) { return p.id === id; }).size;
  try {
    state.workerPools = await putJson('/admin/api/worker-pools', { sizes: { [id]: size } });
    renderStatus();
    toast('Saved. Pool sizes apply at the next hub restart.', 'success');
  } catch (exc) {
    showNumberRow(input, before);
    toast(String(exc.message || exc), 'error');
  }
}
