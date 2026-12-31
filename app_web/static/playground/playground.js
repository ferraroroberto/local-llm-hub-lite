/* Playground tab — one composer with Chat and Transcribe: stacked
 * label/input pairs, rare parameters under More options, segmented max-tokens
 * with a number row, full-width Send. Each mode owns its composer card
 * and its result card; the switch only shows and hides them, so a request in
 * flight keeps running and every mode keeps its last result.
 */

import { els, PLAYGROUND_MODE_KEY } from '../shared/state.js';
import { api, jsonApi, toast } from '../shared/api.js';
import { setHeadLine } from '../shared/rows.js';
import { bindNumberRow, readNumberRow, showNumberRow } from '../_vendored/controls/row-control/number-row.js';

const PLAY_MODES = ['chat', 'transcribe'];
const MODE_LABEL = { chat: 'Chat', transcribe: 'Transcribe' };
// What each mode can run: null until the model list is read, then its count.
const modeModels = { chat: null, transcribe: null };
// A failed model read: the header line says so instead of a count.
let modelsUnconfirmed = false;
let playMode = 'chat';

function readStoredMode() {
  try {
    const stored = localStorage.getItem(PLAYGROUND_MODE_KEY);
    return PLAY_MODES.indexOf(stored) !== -1 ? stored : 'chat';
  } catch (_) { return 'chat'; }   // private mode / blocked storage: Chat
}

/* Show one mode: its switch segment, its composer and its result. Nothing
 * else is touched, so another mode's request and result live on. */
export function setPlayMode(mode) {
  if (PLAY_MODES.indexOf(mode) === -1) mode = 'chat';
  playMode = mode;
  if (els.playMode) {
    els.playMode.querySelectorAll('.segmented-item').forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.mode === mode));
    });
  }
  document.querySelectorAll('#panePlayground .play-composer, #panePlayground .play-result').forEach(function (card) {
    card.hidden = card.dataset.mode !== mode;
  });
  try { localStorage.setItem(PLAYGROUND_MODE_KEY, mode); } catch (_) { /* private mode */ }
  renderPlayHeadLine();
}

/* A mode with no model says so in the header line while it is shown; with
 * no transcription model the Transcribe card shows its empty state in place
 * of the form. */
function setModeModels(mode, count) {
  modeModels[mode] = count;
  if (mode === 'transcribe' && els.transcribeNone && els.transcribeCard) {
    const empty = count === 0;
    els.transcribeNone.hidden = !empty;
    Array.prototype.forEach.call(els.transcribeCard.children, function (child) {
      if (child !== els.transcribeNone && !child.classList.contains('card-header')) child.hidden = empty;
    });
  }
}

function renderPlayHeadLine() {
  const el = els.playHeadLine;
  if (!el) return;
  if (modelsUnconfirmed) {
    setHeadLine(el, [{ text: 'Not confirmed', tone: 'attention' }]);
    return;
  }
  const n = modeModels[playMode];
  if (n === null) return;   // still reading: keep "Reading models…"
  const parts = n === 0
    ? [{ text: playMode === 'transcribe' ? 'No transcription model' : 'No chat model', tone: 'attention' }]
    : [];
  setHeadLine(el, parts, MODE_LABEL[playMode] + ' · ' + n + (n === 1 ? ' model' : ' models'));
}

/* Each result card shows a one-line placeholder until its mode has produced
 * something (a status line, a reply or a transcript). A static `[data-label]`
 * heading is not content: it neither hides the placeholder nor shows while
 * the card is empty (`.is-empty`, panels.css). */
function wireResultPlaceholders() {
  document.querySelectorAll('#panePlayground .play-result').forEach(function (card) {
    const placeholder = card.querySelector('[data-empty]');
    if (!placeholder) return;
    const sync = function () {
      const filled = Array.prototype.some.call(card.children, function (child) {
        if (child === placeholder || child.hidden || child.hasAttribute('data-label')) return false;
        return child.textContent.trim() !== '';
      });
      if (placeholder.hidden !== filled) placeholder.hidden = filled;
      card.classList.toggle('is-empty', !filled);
    };
    new MutationObserver(function (records) {
      if (records.every(function (r) { return r.target === placeholder; })) return;
      sync();
    }).observe(card, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['hidden'] });
    sync();
  });
}

function wirePlayModes() {
  if (els.playMode) {
    els.playMode.addEventListener('click', function (ev) {
      const seg = ev.target.closest('.segmented-item');
      if (seg) setPlayMode(seg.dataset.mode);
    });
  }
  wireResultPlaceholders();
  setPlayMode(readStoredMode());
}

export async function fetchPlaygroundModels() {
  try {
    const body = await jsonApi('/admin/api/playground/models');
    const models = body.models || [];
    modelsUnconfirmed = false;
    setModeModels('chat', models.length);
    setModeModels('transcribe', (body.transcribe_models || []).length);
    if (els.playgroundModel) {
      els.playgroundModel.innerHTML = '';
      models.forEach(function (m) {
        const opt = document.createElement('option');
        opt.value = m.id;
        opt.textContent = m.display_name + ' (' + m.backend + ')';
        opt.dataset.backend = m.backend;
        els.playgroundModel.appendChild(opt);
      });
    }
  } catch (exc) {
    if (String(exc.message) === 'auth required') return;
    modelsUnconfirmed = true;
  }
  renderPlayHeadLine();
}

/* Hidden-input file picker: a "Choose file" button proxies the native
 * input; the selected filename shows in the label to its right. */
function wireFilePicker(input, btn, nameEl) {
  if (!input || !btn) return;
  btn.addEventListener('click', function () { input.click(); });
  input.addEventListener('change', function () {
    if (!nameEl) return;
    const f = input.files && input.files[0];
    nameEl.textContent = f ? f.name : 'No file selected';
  });
}

export function wirePlayground() {
  wirePlayModes();
  if (els.playgroundSendBtn) {
    els.playgroundSendBtn.addEventListener('click', sendPrompt);
  }
  wireTranscribe();
  if (els.playgroundClearBtn) {
    els.playgroundClearBtn.addEventListener('click', function () {
      els.playgroundReply.textContent = '';
      els.playgroundUsage.innerHTML = '';
      els.playgroundLatency.textContent = '';
    });
  }
  // Segmented max-tokens: a preset presses its segment AND mirrors the value
  // into the numeric override. Typing into the override presses the matching
  // preset, or none (the numeric override wins).
  if (els.playgroundMaxTokensSeg) {
    els.playgroundMaxTokensSeg.addEventListener('click', function (ev) {
      const btn = ev.target.closest('button[data-value]');
      if (!btn) return;
      const val = parseInt(btn.dataset.value, 10) || 512;
      els.playgroundMaxTokensSeg.querySelectorAll('.segmented-item').forEach(function (b) {
        b.setAttribute('aria-pressed', String(b === btn));
      });
      if (els.playgroundMaxTokens) showNumberRow(els.playgroundMaxTokens, val);
    });
  }
  if (els.playgroundMaxTokens) {
    // Nothing to save: the value is read when Send is pressed.
    bindNumberRow(els.playgroundMaxTokens, function () {});
    els.playgroundMaxTokens.addEventListener('input', function () {
      if (!els.playgroundMaxTokensSeg) return;
      const current = String(parseInt(els.playgroundMaxTokens.value, 10) || 0);
      els.playgroundMaxTokensSeg.querySelectorAll('.segmented-item').forEach(function (b) {
        b.setAttribute('aria-pressed', String(b.dataset.value === current));
      });
    });
  }
}

async function sendPrompt() {
  const modelSel = els.playgroundModel;
  const prompt = (els.playgroundPrompt.value || '').trim();
  if (!modelSel.value) {
    toast('Pick a model first.', 'error');
    return;
  }
  if (!prompt) {
    toast('Prompt is empty.', 'error');
    return;
  }
  const maxTokens = readNumberRow(els.playgroundMaxTokens);
  if (maxTokens === undefined) {
    els.playgroundMore.open = true;
    return;
  }
  els.playgroundSendBtn.disabled = true;
  els.playgroundReply.textContent = '…';
  els.playgroundUsage.innerHTML = '';
  els.playgroundLatency.textContent = 'sending…';

  const fd = new FormData();
  fd.append('model', modelSel.value);
  fd.append('prompt', prompt);
  fd.append('max_tokens', String(maxTokens));
  const system = (els.playgroundSystem.value || '').trim();
  if (system) fd.append('system', system);
  const t0 = performance.now();
  try {
    const res = await api('/admin/api/playground/send', { method: 'POST', body: fd });
    const body = await res.json().catch(function () { return null; });
    if (!res.ok) {
      const msg = (body && body.detail) || ('HTTP ' + res.status);
      els.playgroundReply.textContent = '[' + res.status + '] ' + msg;
      els.playgroundLatency.textContent = '';
      toast(msg, 'error');
      return;
    }
    const elapsed = (performance.now() - t0).toFixed(0);
    els.playgroundLatency.textContent = elapsed + ' ms';
    els.playgroundReply.textContent = body.text || '(no text)';
    renderUsage(body.usage || {});
  } catch (exc) {
    els.playgroundReply.textContent = String(exc.message || exc);
    toast(String(exc.message || exc), 'error');
  } finally {
    els.playgroundSendBtn.disabled = false;
  }
}

function renderUsage(usage) {
  const grid = els.playgroundUsage;
  if (!grid) return;
  grid.innerHTML = '';
  const rows = [
    ['Input', usage.input_tokens || 0],
    ['Output', usage.output_tokens || 0],
    ['Cache read', usage.cache_read_input_tokens || 0],
    ['Cache write', usage.cache_creation_input_tokens || 0],
  ];
  rows.forEach(function (r) {
    const div = document.createElement('div');
    div.innerHTML = '<span class="muted">' + r[0] + '</span><span>' + r[1] + '</span>';
    grid.appendChild(div);
  });
}

// --------------------------------------------------------------- transcribe
// One audio file → POST /admin/api/playground/transcribe (multipart), which
// forwards it loopback to the hub's /v1/audio/transcriptions proxy. No mic
// recording, no streaming — just the whisper {"text": ...} transcript.
function wireTranscribe() {
  wireFilePicker(els.transcribeFile, els.transcribeFileBtn, els.transcribeFileName);
  if (els.transcribeFile) {
    els.transcribeFile.addEventListener('change', function () {
      if (!els.transcribeBtn) return;
      els.transcribeBtn.disabled = !(els.transcribeFile.files && els.transcribeFile.files[0]);
    });
  }
  if (els.transcribeBtn) {
    els.transcribeBtn.addEventListener('click', transcribe);
  }
}

async function transcribe() {
  const f = els.transcribeFile && els.transcribeFile.files && els.transcribeFile.files[0];
  if (!f) {
    toast('Choose an audio file first.', 'error');
    return;
  }
  els.transcribeBtn.disabled = true;
  els.transcribeResult.textContent = '…';
  if (els.transcribeServedModel) els.transcribeServedModel.textContent = '';
  els.transcribeLatency.textContent = 'transcribing…';

  const fd = new FormData();
  fd.append('file', f);

  const t0 = performance.now();
  try {
    const res = await api('/admin/api/playground/transcribe', { method: 'POST', body: fd });
    const body = await res.json().catch(function () { return null; });
    if (!res.ok) {
      const msg = (body && body.detail) || ('HTTP ' + res.status);
      els.transcribeResult.textContent = '[' + res.status + '] ' + msg;
      els.transcribeLatency.textContent = '';
      toast(msg, 'error');
      return;
    }
    const elapsed = (performance.now() - t0).toFixed(0);
    els.transcribeLatency.textContent = elapsed + ' ms';
    els.transcribeResult.textContent = (body && body.text) || '(no text)';
    // Served model: the X-Hub-Served-Model header the hub stamps on the
    // upstream response, relayed through the admin endpoint's JSON.
    const served = res.headers.get('X-Hub-Served-Model') || (body && body.served_model) || '';
    if (els.transcribeServedModel) {
      els.transcribeServedModel.textContent = served ? 'served by ' + served : '';
    }
  } catch (exc) {
    els.transcribeResult.textContent = String(exc.message || exc);
    els.transcribeLatency.textContent = '';
    toast(String(exc.message || exc), 'error');
  } finally {
    els.transcribeBtn.disabled = false;
  }
}
