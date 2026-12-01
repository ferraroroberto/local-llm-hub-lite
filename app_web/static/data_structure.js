/* Data structure card: how the app's own databases are built.
 *
 * The rows and the sheet are the vendored data-structure's (structure only, never a
 * row of data). Read each time the card opens, never polled.
 */

import { jsonApi } from './api.js';
import { initDataStructure } from './_vendored/data-structure/data-structure.js';

// The Clipboard API is missing or refuses on a plain-http page (a phone on the LAN or
// tailnet), so the fallback copies a selected hidden textarea, still inside the tap. The
// textarea goes inside the open sheet: the page behind a modal is inert, so one placed
// out there never takes focus and the copy takes nothing.
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return;
  } catch (exc) {
    console.warn('clipboard API unavailable, copying the selection:', exc && exc.message);
  }
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.setAttribute('aria-hidden', 'true');
  area.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;';
  const previous = document.activeElement;
  (document.querySelector('.data-structure-sheet') || document.body).appendChild(area);
  try {
    area.focus();
    area.select();
    area.setSelectionRange(0, text.length);
    if (!document.execCommand('copy')) throw new Error('the browser blocked the clipboard');
  } finally {
    area.remove();
    if (previous && previous.focus) previous.focus();
  }
}

export function wireDataStructure() {
  const card = document.getElementById('dataStructureCard');
  if (!card) return;
  const structure = initDataStructure(document.getElementById('dataStructure'), {
    endpoint: '/admin/api/schema',
    fetchJson: jsonApi,
    copyText,
  });
  card.addEventListener('toggle', function () {
    if (card.open) structure.refresh();
  });
}
