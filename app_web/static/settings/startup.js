/* Settings › Startup: which models come up with the hub.
 *
 * Thin view over GET/PATCH /admin/api/startup. One vendored switch per model
 * this computer launches; a flip is saved at once to config/models.local.yaml
 * and the switch only moves once the save confirms (it reverts on a failure).
 * A saved change applies the next time the hub starts: it starts and stops
 * nothing now, and the sheet says so.
 */

import { els, state } from '../shared/state.js';
import { jsonApi, toast } from '../shared/api.js';
import { switchEl, setSwitch } from '../_vendored/controls/switch/switch.js';

function patchStartup(id, withHub) {
  return jsonApi('/admin/api/startup', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id: id, with_hub: withHub }),
  });
}

export async function fetchStartup() {
  try {
    state.startup = (await jsonApi('/admin/api/startup')).models || [];
  } catch (_) {
    if (els.startupSummary) els.startupSummary.textContent = 'not confirmed';
    return;
  }
  renderStartup();
}

function renderStartup() {
  const rows = state.startup;
  if (!rows) return;
  if (els.startupList) els.startupList.replaceChildren(...rows.map(buildRow));
  renderSummary();
}

/* The Settings row's value: how many models come up with the hub. */
function renderSummary() {
  if (!els.startupSummary || !state.startup) return;
  const on = state.startup.filter(function (m) { return m.with_hub; }).length;
  els.startupSummary.textContent = on + ' of ' + state.startup.length + ' start with the hub';
}

function buildRow(m) {
  const li = document.createElement('li');
  li.className = 'startup-row';
  li.dataset.startupId = m.id;

  const label = document.createElement('span');
  label.className = 'startup-row-label';
  label.textContent = m.name;
  li.appendChild(label);

  // The last saved value, so a failed flip after a good one reverts to what is saved.
  let current = m.with_hub;
  const sw = switchEl(current, {
    label: 'Start ' + m.name + ' with the hub',
    onToggle: function (next, btn) {
      if (btn.disabled) return;
      btn.disabled = true;
      patchStartup(m.id, next)
        .then(function (body) {
          current = next;
          setSwitch(btn, next);
          state.startup = body.models || state.startup;
          renderSummary();
          toast('Saved. Applies the next time the hub starts.', 'success');
        })
        .catch(function (exc) {
          setSwitch(btn, current);
          toast(String(exc.message || exc), 'error');
        })
        .finally(function () { btn.disabled = false; });
    },
  });
  sw.dataset.track = 'startup-with-hub';
  li.appendChild(sw);
  return li;
}
