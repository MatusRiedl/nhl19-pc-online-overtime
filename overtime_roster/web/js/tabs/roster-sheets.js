// Roster's spreadsheet buttons and the Import window (app/sheets_ctl.py, docs/notes/spreadsheets.md). Slice sheets;
// calls sheets_export, sheets_import, sheets_import_path, sheets_apply, sheets_take_back, sheets_close, sheets_option.
// Nothing in the roster changes until Apply; Take back drops what the import changed.
import { html } from '../lib.js';
import { useSlice } from '../store.js';
import { call } from '../bridge.js';
import { Button, Modal, Toggle } from '../ui.js';

// Export to spreadsheet / Import spreadsheet: Windows' picker; in a browser Python answers {type: true} and the path
// is typed
export function SheetsButtons({ busy }) {
  const exportFile = async () => {
    const reply = await call('sheets_export');
    if (!reply || !reply.type) return;
    const typed = window.prompt('The full path of a folder for the spreadsheet:', '');
    if (typed && typed.trim()) call('sheets_export', typed.trim());
  };
  const importFile = async () => {
    const reply = await call('sheets_import');
    if (!reply || !reply.type) return;
    const typed = window.prompt('The full path of the spreadsheet (.xlsx or .zip):', '');
    if (typed && typed.trim()) call('sheets_import_path', typed.trim());
  };
  return html`<${Button} small className="ro-sheet-btn" disabled=${busy} onClick=${exportFile}
      title="Write the roster to one .xlsx workbook (players, ratings), in a folder you pick">Export to spreadsheet<//>
    <${Button} small className="ro-sheet-btn" disabled=${busy} onClick=${importFile}
      title="Read a spreadsheet you edited: a preview lists what changes and what is refused. Nothing changes until Apply">Import spreadsheet<//>`;
}

// The preview: what applies, what is refused (sheet, row, column), the OVR notes; then Apply or Take back.
export function SheetsWindow() {
  const v = useSlice('sheets');
  if (!v || !v.open) return null;
  const close = () => call('sheets_close');
  const refused = v.refused || [];
  const items = v.items || [];
  const applied = !!v.result;
  return html`<${Modal} className="ro-sheets" title=${`Import: ${v.name || 'spreadsheet'}`} onClose=${close}
      buttons=${html`
        <span class="ro-mnote">${v.seconds != null ? `Checked ${v.rows} rows in ${v.seconds} s.` : ''}</span>
        ${v.can_take_back && html`<${Button} className="ro-sheet-undo" onClick=${() => call('sheets_take_back')}
          title="Drop every change this import made">Take back import<//>`}
        ${!applied && html`<${Button} kind="pick" disabled=${!items.length}
          onClick=${() => call('sheets_apply')}>Apply (${items.length})<//>`}
        <${Button} onClick=${close}>${applied ? 'Close' : 'Cancel'}<//>`}>
    ${applied && html`<p class="small-note">Applied: ${v.result.changed} changes. Press Save when you are done;
      Take back is there until the next change.</p>`}
    ${!applied && html`<${Toggle} on=${!!(v.opts || {}).settings}
        onChange=${(on) => call('sheets_option', 'settings', on)}>Also import Settings<//>
      <p class="small-note">Settings rows change the game's settings, the Patch switches and the app's preferences.
      Off unless you tick it.</p>`}
    ${!applied && html`<p class="small-note">Nothing has changed yet. Apply writes these changes through the card's
      own checks; Save then keeps them with your other edits.</p>`}
    ${(v.notes || []).map((n) => html`<div class="note caution" key=${n}>${n}</div>`)}
    ${(v.verify || []).length > 0 && html`<h4 class="ro-sheet-h">Verify after this import (${v.verify_count})</h4>
      <p class="small-note">Problems the roster would have that it does not have now. Save checks again.</p>
      <ul class="ro-sheet-list">${v.verify.map((i, n) => html`<li key=${n}><b>${i.level}</b>: ${i.message}</li>`)}
      ${v.verify_count > v.verify.length && html`<li>and ${v.verify_count - v.verify.length} more</li>`}</ul>`}
    <h4 class="ro-sheet-h">Will change (${items.length})</h4>
    ${items.length
      ? html`<ul class="ro-sheet-list">${items.map((it, i) => html`<li key=${i}><b>${it.who}</b>: ${it.words.join(', ')}</li>`)}</ul>`
      : html`<p class="small-note">No changes.</p>`}
    <h4 class="ro-sheet-h">Refused (${refused.length})</h4>
    ${refused.length
      ? html`<table class="ro-sheet-refused"><thead><tr><th>Sheet</th><th>Row</th><th>Column</th><th>Why</th></tr></thead>
          <tbody>${refused.map((r, i) => html`<tr key=${i}><td>${r.sheet}</td><td>${r.row}</td><td>${r.column}</td>
            <td>${r.text}</td></tr>`)}</tbody></table>`
      : html`<p class="small-note">Nothing refused.</p>`}
    ${v.result && v.result.refused && v.result.refused.length > 0 && html`<p class="small-note">${v.result.refused.length} rows refused at Apply.</p>`}
  <//>`;
}
