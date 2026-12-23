/* A model's serving state as the hub derives it (`state` and `reason` on each
 * controllable /admin/api/models row: stopped, loading, ready, adopted,
 * mismatched, failed, unknown). The Models tab reads the chip, the verb
 * enablement and the on-demand label from here, so a row never rebuilds the
 * state from `ownership` and `reachable`. */

/* A row from an older hub sends only `ownership`, read the way it always was. */
export function servingState(m) {
  if (m.state) return m.state;
  if (m.ownership === 'ours') return 'ready';
  return m.ownership === 'external' ? 'adopted' : 'stopped';
}

/* Serves as this row: ready or adopted. Every other state does not. */
export function isServing(m) {
  const s = servingState(m);
  return s === 'ready' || s === 'adopted';
}

/* The row's chip for a state that is not plain running or stopped, else null
 * (the tone map in rows.css): failed is broken, mismatched and unknown need a
 * look, loading is in progress, adopted is a plain fact. */
const CHIPS = {
  loading: { text: 'loading', tone: 'accent' },
  adopted: { text: 'adopted' },
  mismatched: { text: 'mismatched', tone: 'attention' },
  failed: { text: 'failed', tone: 'danger' },
  unknown: { text: 'unknown', tone: 'attention' },
};

export function servingChip(m) {
  return CHIPS[servingState(m)] || null;
}

/* Start is for a row with nothing running; a failed one may be a dead
 * process (restart it) or a hung one (Start answers "already running"). */
export function canStart(m) {
  const s = servingState(m);
  return s === 'stopped' || s === 'failed';
}

/* Stop is for a process of ours: loading, ready, mismatched, or a failed one
 * that may still be alive and hung. Stopping a dead failed one clears the
 * failure. */
export function canStop(m) {
  const s = servingState(m);
  if (s === 'mismatched') return m.ownership === 'ours';
  return s === 'loading' || s === 'ready' || s === 'failed';
}

/* Force stop is for a backend on the port that the hub did not start: an
 * adopted one, or a mismatched one it does not own. */
export function canForceStop(m) {
  const s = servingState(m);
  return s === 'adopted' || (s === 'mismatched' && m.ownership === 'external');
}

/* The word an on-demand row's startup label shows for this state, if any. */
const ON_DEMAND_WORD = {
  loading: 'loading', mismatched: 'mismatched', failed: 'failed', unknown: 'unknown',
};

export function onDemandWord(m) {
  return ON_DEMAND_WORD[servingState(m)] || null;
}
