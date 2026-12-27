// 줄 번호 (쪽 → 줄 번호): the setting of a section is `sections[k].lineNumbers {show, restartType, countBy, distance,
// startNumber}` (the names of HWPX `hp:visibility@showLineNumber` and `hp:lineNumberShape`; hwpx/linenumber.py). A
// section without the key shows none. The numbers are not part of the flow: `numberLines` gives every page of a
// numbered section the number of its first line after layout, and layout.js draws them beside the columns.
//
// HWP 5.0 has no publicly known place for the setting: in a .hwp document it shows and prints, goes into what is saved
// or exported as another format, and is not written into the .hwp file (the dialog and the save say so).

import { h, select, number, row, open } from './dlgkit.js';
import * as U from './units.js';

export const PAGE = 1;
export const SECTION = 2;
export const CONTINUOUS = 3;
const RESTARTS = [[PAGE, '쪽마다 새로 시작'], [SECTION, '구역마다 새로 시작'], [CONTINUOUS, '앞 번호에 이어서']];
const DISTANCE = 1417; // 5 mm: what a section that never had line numbers starts with
const MAX_DISTANCE_MM = 200;
const OFF = { show: false, restartType: 0, countBy: 0, distance: 0, startNumber: 0 };

// The setting a section draws with, or null: {restart, countBy, distance, start} (0 in the file = not set).
export function lineNumbersOf(sec) {
  const s = sec?.lineNumbers;
  if (!s?.show) return null;
  return { restart: s.restartType || PAGE, countBy: Math.max(s.countBy || 1, 1), distance: s.distance || 0, start: s.startNumber || 1 };
}

// The lines of a page that are numbered, in reading order: the lines of the body text (each column), not those of
// tables, text boxes, notes, headers and footers, nor of a paragraph that asks to be left out. Text on both sides of
// an object makes two entries at one height: one line.
export function numberedLines(page) {
  const out = [];
  let prev = null;
  for (const e of page.items) {
    if (e.k !== 'line' || e.zone !== 'body' || e.L.ps.noLineNumber) continue;
    if (!(prev && prev.cs === e.cs && Math.abs(prev.y - e.y) < 1)) out.push(e);
    prev = e;
  }
  return out;
}

// page.ln = the setting plus `first`, the number of the page's first numbered line.
export function numberLines(doc, pages) {
  if (!doc.sections.some(s => s.lineNumbers?.show)) {
    for (const page of pages) delete page.ln;
    return;
  }
  let next = null; // the number the next line gets when the count goes on
  let si = -1;
  for (const page of pages) {
    const ln = lineNumbersOf(doc.sections[page.si]);
    if (!ln) { delete page.ln; continue; }
    if (next === null || ln.restart === PAGE || (ln.restart === SECTION && page.si !== si)) next = ln.start;
    si = page.si;
    page.ln = { ...ln, first: next };
    next += numberedLines(page).length;
  }
}

// The display-list entries of the numbers of a page: right-aligned `distance` left of the column, on the line's
// baseline [관찰: the preview of a 한글-saved file with 줄 번호]. `cs` is the character shape.
// `middle` (the digits' size, in 세로쓰기 only): the number of a line that holds a table or another object stands at
// the middle of the object's extent [관찰: 한글 뷰어].
export function lineNumberEntries(page, cs, middle = 0) {
  if (!page.ln) return [];
  const { first, countBy, distance } = page.ln;
  const out = [];
  numberedLines(page).forEach((e, k) => {
    const n = first + k;
    if (n % countBy) return; // [추정] every countBy-th number: 5, 10, 15 for 5
    const line = e.L.lines[e.li];
    let extent = 0;
    if (middle && e.L.objectOnly) extent = e.L.blocks.reduce((t, b) => t + b.obj.h, 0);
    else if (middle && line.boxes.some(b => b.type === 'obj')) extent = line.ascent + line.descent;
    out.push({ k: 'text', lineNo: true, x: e.cx0 - distance, y: e.y + (extent ? extent / 2 + middle * 0.35 : line.ascent), text: String(n), cs, anchor: 'end' });
  });
  return out;
}

const methods = {
  // The setting of section `si` as the file has it (the defaults of a section without one).
  lineNumberSetting(si = this.focusSection()) {
    return { ...OFF, ...this.doc.sections[si]?.lineNumbers };
  },

  // Give the sections `sis` the setting. Returns false when nothing changes.
  setLineNumbers(sis, setting) {
    if (this.readOnly) return false;
    let changed = false;
    const sections = this.doc.sections.map((s, i) => {
      if (!sis.includes(i) || JSON.stringify(this.lineNumberSetting(i)) === JSON.stringify({ ...OFF, ...setting })) return s;
      changed = true;
      return { ...s, lineNumbers: { ...OFF, ...setting } };
    });
    if (!changed) return false;
    this.commit({ ...this.doc, sections }, this.sel);
    return true;
  },
};

export function installLineNumbers(Editor) {
  Object.assign(Editor.prototype, methods);
}

// ------------------------------------------------------------------ UI --

export function openLineNumberDialog(editor) {
  const si = editor.focusSection();
  const cur = editor.lineNumberSetting(si);
  const fresh = !cur.show && !cur.countBy && !cur.restartType; // never set
  const check = (id, on) => h('input', { id, type: 'checkbox', checked: on });
  const rows = [
    row('', h('label', { class: 'inline' }, check('ln-show', cur.show || fresh), ' 줄 번호 표시')),
    row('번호 매기기', select('ln-restart', RESTARTS, cur.restartType || PAGE)),
    row('시작 번호', number('ln-start', cur.startNumber || 1, { min: 1, max: 65535 })),
    row('표시 간격 (줄)', number('ln-count', cur.countBy || 1, { min: 1, max: 100 })),
    row(U.tr('본문과의 거리 (mm)'), number('ln-distance', U.fromUnits(fresh ? DISTANCE : cur.distance), { min: 0, max: U.fromMm(MAX_DISTANCE_MM), step: U.step() })),
    row('', h('label', { class: 'inline' }, check('ln-all', false), ' 모든 구역에 적용')),
  ];
  if (editor.doc.format === 'hwp' || editor.fileFormat === 'hwp') {
    rows.push(h('div', { class: 'info', id: 'ln-hwp', text: 'HWP(.hwp) 파일에는 줄 번호 설정을 저장할 수 없습니다. 화면과 인쇄에는 적용되고, HWPX(.hwpx)로 저장하면 남습니다.' }));
  }
  if (editor.readOnly) rows.push(h('div', { class: 'info', text: '읽기 전용 문서라서 바꿀 수 없습니다.' }));
  const dlg = open(editor, {
    id: 'linenumber-dialog', title: `줄 번호 (${si + 1}구역)`, okLabel: '설정', rows,
    onApply: d => {
      const q = id => d.querySelector(`#ln-${id}`);
      const whole = (id, max, what) => {
        const v = Number(q(id).value);
        if (!Number.isInteger(v) || v < 1 || v > max) throw new Error(`${what}은(는) 1에서 ${max} 사이여야 합니다.`);
        return v;
      };
      const far = Number(q('distance').value);
      if (q('distance').value === '' || !Number.isFinite(far) || far < 0 || far > U.fromMm(MAX_DISTANCE_MM)) throw new Error('본문과의 거리를 0 이상의 알맞은 값으로 쓰세요.');
      const show = q('show').checked;
      const setting = {
        show, restartType: Number(q('restart').value), startNumber: whole('start', 65535, '시작 번호'),
        countBy: whole('count', 100, '표시 간격'), distance: U.toUnits(far),
      };
      const all = q('all').checked;
      const sis = all ? editor.doc.sections.map((_, i) => i) : [si];
      // nothing to turn off where there never was anything
      editor.setLineNumbers(show ? sis : sis.filter(i => editor.lineNumberSetting(i).show), setting);
      return null;
    },
  });
  if (editor.readOnly) dlg.querySelector('#linenumber-dialog-ok').disabled = true;
  return dlg;
}

export function defineLineNumberCommands(registry, app) {
  registry.define([
    { id: 'page.lineNumbers', el: 'pg-linenum', label: '줄 번호', menuLabel: '줄 번호…',
      tip: '줄 번호 (본문 옆에 줄 번호 표시, 시작 번호, 간격, 본문과의 거리)', run: () => openLineNumberDialog(app.editor), keepFocus: true,
      icon: '<path d="M9 4h8 M9 8h8 M9 12h8 M9 16h8"/><path d="M3 4h2 M3 8h2 M3 12h2 M3 16h2"/>' },
  ]);
}
