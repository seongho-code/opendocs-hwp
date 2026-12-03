// 줄 격자 / 글자 격자 (편집 용지) and 원고지 (쪽 → 원고지).
//
// The grid is a property of the section, `sections[k].grid = {line, char, wonggoji}` (app/sections.py): layout.js
// lays the body text out on it (줄 격자: whole rows, 글자 격자: one character per cell, 원고지 정서법: only lower-case
// letters and digits go two to a cell). 원고지 is that grid plus a page whose size and margins fit the squares, plus
// a 양쪽 바탕쪽 that draws the squares as lines (한글 draws them with a master page too [추정]).
//
// 원고지 off puts the page back as it was (the page before 원고지 is remembered in `sec.wonggoji.before` only in the
// browser session; a reopened file gets an A4 page [추정]) and removes the squares, but only a master page that
// holds nothing but such lines (it is the one 원고지 made).

import * as M from './model.js';
import { geometry } from './layout.js';
import { newOid } from './objects.js';
import { openDialog, row, select } from './pagesetup.js';

const A4 = { width: 59528, height: 84188 };

// 200자 / 400자 / 1000자: columns x rows of squares and the square's side (HWPUNIT). [추정] the real 한글 presets
// are not public; these fit A4 (1000자 is the 25 x 40 sheet).
export const SIZES = [
  { id: '200', label: '200자 (20 x 10)', cols: 20, rows: 10, cell: 2268 },
  { id: '400', label: '400자 (20 x 20)', cols: 20, rows: 20, cell: 2268 },
  { id: '1000', label: '1000자 (25 x 40)', cols: 25, rows: 40, cell: 1843 },
];
export const COLORS = [['#000000', '검정'], ['#2E7D32', '초록'], ['#8B5A2B', '갈색'], ['#C0392B', '빨강']];

// The page that fits a preset: the squares are centred across, 200자/400자 start 30 mm from the top.
export function pageFor(size, base = {}) {
  const { cols, rows, cell } = size;
  const w = cols * cell;
  const h = rows * cell;
  const left = Math.floor((A4.width - w) / 2);
  const top = rows >= 40 ? Math.floor((A4.height - h) / 2) : 8504;
  return {
    ...base, width: A4.width, height: A4.height, landscape: false, binding: 'LEFT_ONLY', gutter: 0,
    left, right: A4.width - w - left, top, bottom: A4.height - h - top, header: 0, footer: 0,
  };
}

// Is this master page what 원고지 makes (only line shapes)?
export function isManuscriptMaster(mp) {
  if (!mp || mp.type !== 'BOTH') return false;
  let n = 0;
  for (const p of mp.paragraphs) {
    for (const it of p.items) {
      if ('t' in it) { if (it.t) return false; continue; }
      if (it.kind !== 'shape' || it.shape?.type !== 'line') return false;
      n += 1;
    }
  }
  return n >= 4;
}

// The squares as line items (positions relative to the text area, which the master page covers).
export function gridLines(size, color, cs) {
  const { cols, rows, cell } = size;
  const w = cols * cell;
  const h = rows * cell;
  const items = [];
  let z = 0;
  const line = (x, y, lw, lh) => {
    const tmp = M.newTmp();
    items.push({
      tmp, c: `~${tmp}`, cs, kind: 'shape', inline: false, width: lw, height: lh, zOrder: z++, outMargin: [0, 0, 0, 0], oid: newOid(),
      pos: { vertRelTo: 'PAGE', horzRelTo: 'PAGE', vertAlign: 'TOP', horzAlign: 'LEFT', vertOffset: y, horzOffset: x,
        flowWithText: false, allowOverlap: true, textWrap: 'BEHIND_TEXT', textFlow: 'BOTH_SIDES' },
      shape: { type: 'line', orig: [lw, lh], m: [1, 0, 0, 0, 1, 0], line: { color, width: 12, style: 'SOLID' }, points: [[0, 0], [lw, lh]] },
    });
  };
  for (let c = 0; c <= cols; c++) line(c * cell, 0, 0, h);
  for (let r = 0; r <= rows; r++) line(0, r * cell, w, 0);
  return items;
}

const methods = {
  // The grid of section si (never undefined).
  gridOf(si = this.pageSection()) {
    return this.doc.sections[si]?.grid || { line: 0, char: 0, wonggoji: false };
  },

  // Set the grid of the caret's section (or all); `page` changes are applied in the same step.
  setGrid(grid, all = false, page = null) {
    const si = this.pageSection();
    const sections = this.doc.sections.map((s, i) => (all || i === si ? {
      ...s, grid: { ...(s.grid || { line: 0, char: 0, wonggoji: false }), ...grid }, ...(page ? { page: { ...s.page, ...page } } : {}),
    } : s));
    this.commit({ ...this.doc, sections }, this.sel);
    return true;
  },

  // 원고지 on: grid + page + the squares on the 양쪽 바탕쪽. `scope` 'section' | 'all'. Returns null or the reason.
  setManuscript({ size, color, scope = 'section' }) {
    const spec = SIZES.find(s => s.id === size);
    if (!spec) return '원고지 종류를 고르세요.';
    const here = this.pageSection();
    const todo = this.doc.sections.map((s, i) => i).filter(i => scope === 'all' || i === here);
    for (const i of todo) {
      const mp = (this.doc.sections[i].masterPages || []).find(m => m.type === 'BOTH');
      if (mp && !isManuscriptMaster(mp)) return `${i + 1}구역에는 원고지가 아닌 양쪽 바탕쪽이 있습니다. 먼저 바탕쪽을 지우세요.`;
    }
    this.msBefore = this.msBefore || new Map();
    const sections = this.doc.sections.map((s, i) => {
      if (!todo.includes(i)) return s;
      const key = s.key || s.tmp;
      if (!this.manuscriptOn(i) && !this.msBefore.has(key)) this.msBefore.set(key, s.page);
      const page = pageFor(spec, s.page);
      const g = geometry({ ...s, page });
      const like = this.styleLike('바탕글', s.paragraphs[0]);
      const para = items => ({ ps: like.ps, st: like.st, pageBreak: false, columnBreak: false, ecs: like.cs, items, tmp: M.newTmp() });
      const old = (s.masterPages || []).find(m => m.type === 'BOTH');
      const items = gridLines(spec, color, like.cs);
      const mp = old
        ? { ...old, width: Math.round(g.body.w), height: Math.round(g.body.h), paragraphs: [para(items)] }
        : { tmp: M.newTmp(), type: 'BOTH', pageNumber: 0, pageDuplicate: false, pageFront: false,
          width: Math.round(g.body.w), height: Math.round(g.body.h), paragraphs: [para(items)] };
      const masterPages = old ? s.masterPages.map(m => (m === old ? mp : m)) : [...(s.masterPages || []), mp];
      return { ...s, page, grid: { line: spec.cell, char: spec.cell, wonggoji: true }, masterPages };
    });
    this.commit({ ...this.doc, sections }, this.sel);
    return null;
  },

  // 원고지 off: no grid, the squares go, the page margins become the usual ones.
  clearManuscript(scope = 'section') {
    const here = this.pageSection();
    const sections = this.doc.sections.map((s, i) => {
      if (scope !== 'all' && i !== here) return s;
      const out = { ...s, grid: { line: 0, char: 0, wonggoji: false } };
      const mps = s.masterPages || [];
      if (mps.some(isManuscriptMaster)) {
        out.masterPages = mps.filter(m => !isManuscriptMaster(m)); // [] deletes (a missing list means "unchanged")
        const was = this.msBefore?.get(s.key || s.tmp);
        out.page = was ? { ...was } : { ...s.page, left: 8504, right: 8504, top: 5668, bottom: 4252, header: 4252, footer: 4252 };
      }
      return out;
    });
    this.commit({ ...this.doc, sections }, this.sel);
    return true;
  },

  // 원고지 is on in the caret's section.
  manuscriptOn(si = this.pageSection()) {
    const s = this.doc.sections[si];
    return !!s?.grid?.wonggoji && (s.masterPages || []).some(isManuscriptMaster);
  },
};

export function installManuscript(Editor) {
  Object.assign(Editor.prototype, methods);
}

// ------------------------------------------------------------------ UI --

export function openManuscriptDialog(editor) {
  const si = editor.pageSection();
  const on = editor.manuscriptOn();
  const dlg = openDialog(editor, {
    id: 'manuscript-dialog', title: '원고지', okLabel: '설정',
    rows: [
      row('원고지', select('ms-size', [['off', '쓰지 않음 (보통 쪽)'], ...SIZES.map(s => [s.id, s.label])], on ? guess(editor, si) : '400')),
      row('선 색', select('ms-color', COLORS, currentColor(editor, si))),
      row('적용 범위', select('ms-scope', [['section', `현재 구역 (${si + 1}구역)`], ['all', '문서 전체']], 'section')),
    ],
    note: openNote(),
    onApply: d => {
      const q = id => d.querySelector(`#${id}`);
      const size = q('ms-size').value;
      if (size === 'off') return editor.clearManuscript(q('ms-scope').value) ? null : '원고지를 끌 수 없습니다.';
      return editor.setManuscript({ size, color: q('ms-color').value, scope: q('ms-scope').value });
    },
  });
  if (!on) dlg.querySelector('#ms-size').value = '400';
  return dlg;
}

function openNote() {
  const p = document.createElement('p');
  p.className = 'dlg-note';
  p.textContent = '쪽 크기와 여백을 칸에 맞추고, 칸마다 글자 한 자씩 들어가도록 줄 격자·글자 격자를 켭니다. 영문 소문자와 숫자는 한 칸에 두 자씩 들어갑니다.';
  return p;
}

// The squares of the section's 원고지 master page: the preset they match.
function guess(editor, si) {
  const mp = (editor.doc.sections[si].masterPages || []).find(isManuscriptMaster);
  const n = mp ? mp.paragraphs.reduce((a, p) => a + p.items.filter(it => !('t' in it)).length, 0) : 0;
  const hit = SIZES.find(s => s.cols + s.rows + 2 === n);
  return hit ? hit.id : '400';
}

function currentColor(editor, si) {
  const mp = (editor.doc.sections[si].masterPages || []).find(isManuscriptMaster);
  const it = mp?.paragraphs[0]?.items.find(x => !('t' in x));
  const c = it?.shape?.line?.color;
  return COLORS.some(([v]) => v === c) ? c : COLORS[0][0];
}

export function defineManuscriptCommands(registry, app) {
  const { editor } = app;
  registry.define([
    { id: 'page.manuscript', el: 'pg-manuscript', label: '원고지', menuLabel: '원고지…', tip: '원고지 쓰기: 칸마다 글자 한 자 (쪽 → 원고지)',
      run: () => openManuscriptDialog(editor), keepFocus: true, noRibbon: true,
      checked: ctx => !!ctx.editor.manuscriptOn?.(),
      icon: '<rect x="3" y="3" width="14" height="14"/><path d="M3 8h14 M3 13h14 M8 3v14 M13 3v14"/>' },
  ]);
}
