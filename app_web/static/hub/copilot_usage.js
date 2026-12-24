/* Copilot usage card: sessions and requests from Copilot's own files on this
 * computer. Read each time the card opens, never polled. A number the server
 * could not establish arrives as null and reads "unknown", never 0.
 */

import { jsonApi, escapeHtml } from '../shared/api.js';

const WINDOWS = ['7', '30'];

function plural(count, one, many) {
  return count + ' ' + (count === 1 ? one : many);
}

function row(label, source, field) {
  return '<tr data-field="' + field + '"><td>' + label + '</td>' + WINDOWS.map(function (days) {
    const value = source.windows[days][field];
    return Number.isFinite(value) ? '<td>' + value + '</td>' : '<td class="muted">unknown</td>';
  }).join('') + '</tr>';
}

function notes(source) {
  const out = [];
  if (source.state === 'unknown') out.push(source.reason);
  if (source.unreadable_files) {
    out.push(plural(source.unreadable_files, 'session file', 'session files') + ' could not be read in full, so these counts may be low');
  }
  if (source.sessions_without_totals) {
    out.push(plural(source.sessions_without_totals, 'session has', 'sessions have') + ' no request total yet (still running, or ended without one)');
  }
  return out.map(function (note) {
    return '<p class="muted small">' + escapeHtml(source.label + ': ' + note) + '.</p>';
  }).join('');
}

function render(body) {
  const tables = body.sources.map(function (source) {
    return '<tbody data-source="' + escapeHtml(source.id) + '">' +
      '<tr><th scope="rowgroup" colspan="3">' + escapeHtml(source.label) + '</th></tr>' +
      row('Sessions', source, 'sessions') + row('Requests', source, 'requests') +
      '</tbody>';
  }).join('');
  return '<div class="counters-wrap"><table class="counters copilot-usage">' +
    '<thead><tr><th></th><th scope="col">7 days</th><th scope="col">30 days</th></tr></thead>' +
    tables + '</table></div>' +
    body.sources.map(notes).join('') +
    '<p class="muted small">Read from this computer’s Copilot session files at ' +
    escapeHtml(new Date(body.read_at * 1000).toLocaleString()) + '.</p>';
}

export function wireCopilotUsage() {
  const card = document.getElementById('copilotUsageCard');
  const target = document.getElementById('copilotUsage');
  if (!card || !target) return;
  card.addEventListener('toggle', async function () {
    if (!card.open) return;
    target.innerHTML = '<p class="muted small">Reading…</p>';
    try {
      target.innerHTML = render(await jsonApi('/admin/api/copilot/usage'));
    } catch (exc) {
      console.warn('copilot usage read failed:', exc && exc.message);
      target.innerHTML = '<p class="muted small">Usage unknown: the hub could not read it.</p>';
    }
  });
}
