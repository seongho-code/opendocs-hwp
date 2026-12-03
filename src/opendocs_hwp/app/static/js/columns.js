// 다단 설정 (쪽 > 다단 설정), 단 나누기 (Ctrl+Shift+Enter) and 다단 나누기 (Ctrl+Alt+Enter).
//
// A column definition is a `cold` control at the start of a paragraph (item `cols`, see app/columns.py); the
// columns apply from that paragraph on until the next `cold`. The dialog changes the definition in force at the
// caret (현재 다단, edited in place), starts a new column region at the caret (새 다단으로: a new `cold` at the
// start of the caret's paragraph, splitting the paragraph when the caret is inside the text) or sets the whole
// section (구역 전체: the first definition, later ones are removed). Unequal widths are stored as relative sizes
// that add up to 32768 (see COLUMN_RELATIVE_TOTAL in layout.js); the dialog shows them in mm on the section's text
// width. Installed on the Editor prototype (installColumns); the UI is set up by setupColumnsUi.

import * as M from './model.js';
import { COLUMN_RELATIVE_TOTAL, geometry } from './layout.js';
import { h, number, openDialog, row, select, unitsOf, mmOf } from './pagesetup.js';
import * as U from './units.js';

export const COLUMN_TYPES = [['NEWSPAPER', '일반 다단'], ['BALANCED_NEWSPAPER', '배분 다단'], ['PARALLEL', '평행 다단']];
export const COLUMN_LAYOUTS = [['LEFT', '왼쪽부터'], ['RIGHT', '오른쪽부터'], ['MIRROR', '맞쪽']];
export const LINE_TYPES = [['NONE', '없음'], ['SOLID', '실선'], ['DOT', '파선'], ['DASH', '점선'], ['DASH_DOT', '일점쇄선'],
  ['DASH_DOT_DOT', '이점쇄선'], ['LONG_DASH', '긴 파선'], ['CIRCLE', '원형 점선'], ['DOUBLE_SLIM', '이중선'],
  ['SLIM_THICK', '가는-굵은 이중선'], ['THICK_SLIM', '굵은-가는 이중선'], ['SLIM_THICK_SLIM', '가는-굵은-가는 삼중선']];
export const LINE_WIDTHS = [0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0];
export const SCOPES = [['current', '현재 다단'], ['new', '새 다단으로'], ['section', '구역 전체']];
const MIN_COLUMN = 500; // HWPUNIT (about 1.8 mm)
const MAX_COLUMNS = 20; // the dialog's limit (the file format allows 255)
const DEFAULT_GAP = 2268; // 8 mm

export const SINGLE = { count: 1, type: 'NEWSPAPER', layout: 'LEFT', same: true, gap: 0, widths: [], gaps: [], line: null };

// Widths and gaps (any unit; the last gap is ignored) as relative sizes that add up to 32768.
export function relativeWidths(widths, gaps) {
  const n = widths.length;
  const gs = [...gaps.slice(0, n - 1), 0];
  const total = widths.reduce((a, b) => a + b, 0) + gs.reduce((a, b) => a + b, 0);
  const k = COLUMN_RELATIVE_TOTAL / total;
  const w = widths.map(v => Math.max(Math.round(v * k), 1));
  const g = gs.map(v => Math.round(v * k));
  w[n - 1] += COLUMN_RELATIVE_TOTAL - w.reduce((a, b) => a + b, 0) - g.reduce((a, b) => a + b, 0);
  return [w, g];
}

// Unequal widths in HWPUNIT on a text width (relative sizes are scaled, other totals are HWPUNIT already).
export function absoluteWidths(cols, bodyW) {
  const n = cols.count;
  const ws = cols.widths.slice(0, n);
  const gs = [...cols.gaps.slice(0, n - 1), 0];
  const total = ws.reduce((a, b) => a + b, 0) + gs.reduce((a, b) => a + b, 0);
  const k = Math.abs(total - COLUMN_RELATIVE_TOTAL) <= 2 * n ? bodyW / total : 1;
  return [ws.map(v => v * k), gs.map(v => v * k)];
}

// The column definition from the dialog's values (mm for lengths); { error } when it cannot be.
export function colsFromForm(v, base, bodyW) {
  const count = Math.round(v.count);
  if (!Number.isFinite(count) || count < 1 || count > MAX_COLUMNS) return { error: `단 개수는 1에서 ${MAX_COLUMNS} 사이여야 합니다.` };
  const out = { count, type: v.type, layout: v.layout, same: true, gap: 0, widths: [], gaps: [], line: null };
  if (count > 1) {
    if (v.line.type !== 'NONE') out.line = { type: v.line.type, width: v.line.width, color: v.line.color.toUpperCase() };
    if (v.same) {
      const known = [base?.gap].filter(u => u !== undefined);
      out.gap = known.find(u => mmOf(u) === v.gap) ?? unitsOf(v.gap);
      if (!Number.isFinite(out.gap) || out.gap < 0) return { error: '단 간격은 0 이상이어야 합니다.' };
      if ((bodyW - out.gap * (count - 1)) / count < MIN_COLUMN) return { error: '단 간격이 너무 커서 단 너비가 남지 않습니다.' };
    } else {
      if (v.widths.length !== count || v.widths.some(x => !Number.isFinite(x) || x <= 0)) return { error: '단 너비는 0보다 커야 합니다.' };
      if (v.gaps.some(x => !Number.isFinite(x) || x < 0)) return { error: '단 간격은 0 이상이어야 합니다.' };
      const ws = v.widths.map(unitsOf);
      const gs = v.gaps.map(unitsOf);
      const [rw, rg] = relativeWidths(ws, gs);
      const total = ws.reduce((a, b) => a + b, 0) + gs.slice(0, count - 1).reduce((a, b) => a + b, 0);
      if (ws.some(w => w * bodyW / total < MIN_COLUMN)) return { error: '너비가 너무 좁은 단이 있습니다.' };
      out.same = false;
      out.widths = rw;
      out.gaps = rg;
    }
  }
  return { cols: out };
}

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const methods = {
  // Paragraph index (in the caret's section body) the caret belongs to: the paragraph itself, or the body
  // paragraph holding the table/note the caret is inside.
  bodyParaOfCaret() {
    const idx = M.indexOf(this.doc);
    let info = idx.lists.get(this.sel.focus.list);
    let para = this.sel.focus.para;
    while (info?.parent) {
      para = info.parent.para;
      info = idx.lists.get(info.parent.list);
    }
    return { si: info?.sec ?? 0, para };
  },

  // The column definitions of the caret's section: [{pi, index, item}], and the one in force at the caret.
  columnState() {
    const { si, para } = this.bodyParaOfCaret();
    const paras = this.doc.sections[si].paragraphs;
    const defs = [];
    paras.forEach((p, pi) => p.items.forEach((item, index) => {
      if (!('t' in item) && item.kind === 'cold' && item.cols) defs.push({ pi, index, item });
    }));
    const current = [...defs].reverse().find(d => d.pi <= para) || null;
    return { si, para, defs, current, cols: current?.item.cols || SINGLE, body: geometry(this.doc.sections[si]).body.w };
  },

  // Apply `cols` to the current region (`scope` 'current'), as a new region at the caret ('new') or to the whole
  // section ('section').
  setColumns(cols, scope) {
    const st = this.columnState();
    const sec = this.doc.sections[st.si];
    const paras = sec.paragraphs.slice();
    const mk = (cs, tmp = M.newTmp()) => ({ tmp, c: `~${tmp}`, cs, kind: 'cold', cols });
    const withCols = d => {
      const p = paras[d.pi];
      const items = p.items.slice();
      items[d.index] = { ...d.item, cols };
      paras[d.pi] = { ...p, items };
    };
    let caret = this.sel;
    if (scope === 'new') {
      if (!this.canPlacePageControl()) return false;
      const { doc, pos } = this.withoutSelection(false);
      const list = M.paragraphsOf(doc, pos.list).slice();
      const p = list[pos.para];
      const own = p.items.findIndex(it => !('t' in it) && it.kind === 'cold');
      if (own >= 0 && pos.off <= M.canonical(p, 0)) {
        // the paragraph already starts a region: change that one
        const items = p.items.slice();
        items[own] = { ...items[own], cols };
        list[pos.para] = { ...p, items };
        this.commit(M.withList(doc, pos.list, list), { anchor: pos, focus: pos });
        return true;
      }
      const cs = this.typingShape(doc, pos);
      let second;
      let at;
      if (pos.off <= M.canonical(p, 0)) {
        // after the definitions that already lead the paragraph (a section definition)
        let lead = 0;
        while (lead < p.items.length && !('t' in p.items[lead]) && M.STICKY.has(p.items[lead].kind)) lead += 1;
        second = { ...p, items: [...p.items.slice(0, lead), mk(cs), ...p.items.slice(lead)] };
        list[pos.para] = second;
        at = pos.para;
      } else {
        const [a, b] = M.splitPara(p, pos.off);
        second = { ...b, items: [mk(cs), ...b.items] };
        list.splice(pos.para, 1, a, second);
        at = pos.para + 1;
      }
      const next = { list: pos.list, para: at, off: M.canonical(second, 0) };
      this.commit(M.withList(doc, pos.list, list), { anchor: next, focus: next });
      return true;
    }
    if (scope === 'section' && st.defs.length) {
      withCols(st.defs[0]);
      // later definitions of the section would override this one: drop them
      for (const d of st.defs.slice(1)) {
        const p = paras[d.pi];
        paras[d.pi] = { ...p, items: p.items.filter(it => it !== d.item) };
      }
    } else if (scope === 'current' && st.current) {
      withCols(st.current);
    } else {
      // no definition yet: a new one in the section's first paragraph, after its section definition
      const p = paras[0];
      const at = p.items.findIndex(it => !('t' in it) && it.kind === 'secd') + 1;
      const items = p.items.slice();
      items.splice(at, 0, mk(p.ecs ?? 0));
      paras[0] = { ...p, items };
      caret = null;
    }
    const sections = this.doc.sections.map((s, i) => (i === st.si ? { ...s, paragraphs: paras } : s));
    this.commit({ ...this.doc, sections }, caret || this.sel);
    return true;
  },

  // 단 나누기: the text after the caret starts the next column.
  breakColumn() {
    if (!this.canPlacePageControl()) return false;
    const { doc, pos } = this.withoutSelection(false);
    const paras = M.paragraphsOf(doc, pos.list);
    const [a, b] = M.splitPara(paras[pos.para], pos.off);
    const second = { ...b, columnBreak: true };
    const next = [...paras.slice(0, pos.para), a, second, ...paras.slice(pos.para + 1)];
    const caret = { list: pos.list, para: pos.para + 1, off: M.canonical(second, 0) };
    this.commit(M.withList(doc, pos.list, next), { anchor: caret, focus: caret });
    return true;
  },

  // 다단 나누기: a new column region (the same columns) starts at the caret.
  splitColumnRegion() {
    const st = this.columnState();
    return this.setColumns(st.cols, 'new');
  },
};

export function installColumns(Editor) {
  Object.assign(Editor.prototype, methods);
}

// ------------------------------------------------------------------- UI --

export function openColumnsDialog(editor) {
  const st = editor.columnState();
  const cur = st.cols;
  const body = st.body;
  const mm = (id, units, extra = {}) => number(id, mmOf(units), { min: 0, max: 5000, step: U.step(), ...extra });
  const startCount = cur.count > 1 ? cur.count : 2;
  const startGap = cur.count > 1 && cur.same ? cur.gap : (cur.gaps?.[0] || DEFAULT_GAP);
  const line = cur.line || { type: 'NONE', width: 0.12, color: '#000000' };
  if (!LINE_WIDTHS.includes(line.width)) line.width = 0.12;
  const colorInput = h('input', { id: 'cd-line-color', type: 'color', value: line.color });
  const perColumn = h('div', { id: 'cd-percol', class: 'percol' });
  const rows = [
    row('종류', select('cd-type', COLUMN_TYPES, cur.type)),
    row('단 개수', number('cd-count', startCount, { min: 1, max: MAX_COLUMNS })),
    row('단 방향', select('cd-layout', COLUMN_LAYOUTS, cur.layout)),
    row('단 너비 동일하게', h('input', { id: 'cd-same', type: 'checkbox', checked: cur.same })),
    row(U.tr('단 간격 (mm)'), mm('cd-gap', startGap)),
    perColumn,
    row('구분선 종류', select('cd-line-type', LINE_TYPES, line.type)),
    row('구분선 굵기 (mm)', select('cd-line-width', LINE_WIDTHS.map(w => [String(w), String(w)]), String(line.width))),
    row('구분선 색', colorInput),
    row('적용 범위', select('cd-scope', SCOPES, st.current ? 'current' : 'section')),
  ];
  const dlg = openDialog(editor, {
    id: 'columns-dialog', title: '다단 설정', okLabel: '설정', rows,
    note: h('div', { id: 'cd-note', class: 'note', text: `본문 너비 ${mmOf(body)} ${U.label()}` }),
    onApply: d => {
      const q = id => d.querySelector(`#${id}`);
      const count = Math.round(Number(q('cd-count').value));
      const same = q('cd-same').checked;
      const v = {
        count, type: q('cd-type').value, layout: q('cd-layout').value, same, gap: Number(q('cd-gap').value),
        widths: [], gaps: [], line: { type: q('cd-line-type').value, width: Number(q('cd-line-width').value), color: q('cd-line-color').value },
      };
      if (!same) {
        for (let k = 0; k < count; k++) {
          v.widths.push(Number(q(`cd-w${k}`)?.value));
          if (k + 1 < count) v.gaps.push(Number(q(`cd-g${k}`)?.value));
        }
      }
      const r = colsFromForm(v, cur.same ? cur : null, body);
      if (r.error) return r.error;
      if (!editor.setColumns(r.cols, q('cd-scope').value)) return '문단 본문에서만 새 다단으로 바꿀 수 있습니다 (표·머리말·각주 안은 안 됩니다).';
      return null;
    },
  });
  const q = id => dlg.querySelector(`#${id}`);
  // the per-column widths and gaps (mm) of an unequal definition; they start from the definition (or equal shares)
  const fill = () => {
    const n = Math.max(Math.min(Math.round(Number(q('cd-count').value)) || 1, MAX_COLUMNS), 1);
    perColumn.replaceChildren();
    let ws;
    let gs;
    if (!cur.same && cur.count === n) [ws, gs] = absoluteWidths(cur, body);
    else {
      const gap = unitsOf(Number(q('cd-gap').value) || 0);
      ws = Array(n).fill(Math.max((body - gap * (n - 1)) / n, MIN_COLUMN));
      gs = Array(n).fill(gap);
    }
    for (let k = 0; k < n; k++) {
      perColumn.append(row(U.tr(`${k + 1}단 너비 (mm)`), mm(`cd-w${k}`, ws[k], { min: U.step() })));
      if (k + 1 < n) perColumn.append(row(U.tr(`${k + 1}-${k + 2}단 간격 (mm)`), mm(`cd-g${k}`, gs[k])));
    }
  };
  const refresh = () => {
    const multi = Math.round(Number(q('cd-count').value)) > 1;
    const eq = q('cd-same').checked;
    q('cd-gap').closest('.row').hidden = !multi || !eq;
    perColumn.hidden = !multi || eq;
    for (const id of ['cd-layout', 'cd-same', 'cd-line-type', 'cd-line-width', 'cd-line-color', 'cd-type']) q(id).closest('.row').hidden = !multi;
  };
  q('cd-count').addEventListener('input', () => { fill(); refresh(); });
  q('cd-same').addEventListener('change', () => { fill(); refresh(); });
  q('cd-gap').addEventListener('input', () => { if (!q('cd-same').checked) fill(); });
  fill();
  refresh();
  return dlg;
}

// The 쪽 toolbar buttons and the keys Ctrl+Shift+Enter (단 나누기) and Ctrl+Alt+Enter (다단 나누기).
export function setupColumnsUi({ editor, toast, $ }) {
  const bind = (id, fn) => {
    const el = $(id);
    if (!el) return;
    el.addEventListener('mousedown', e => e.preventDefault());
    el.addEventListener('click', () => { fn(); if (!document.querySelector('dialog[open]')) editor.focus(); });
  };
  const columnBreak = () => { if (!editor.breakColumn()) toast('단 나누기는 본문에서만 할 수 있습니다.', 'error'); };
  const regionBreak = () => { if (!editor.splitColumnRegion()) toast('다단 나누기는 본문에서만 할 수 있습니다.', 'error'); };
  bind('#pg-columns', () => openColumnsDialog(editor));
  bind('#pg-colbreak', columnBreak);
  bind('#pg-colsplit', regionBreak);
  editor.input.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229 || e.key !== 'Enter') return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.shiftKey && !e.altKey) {
      e.preventDefault();
      e.stopImmediatePropagation();
      columnBreak();
    } else if (mod && e.altKey && !e.shiftKey) {
      e.preventDefault();
      e.stopImmediatePropagation();
      regionBreak();
    }
  }, true);
  return {
    refresh() {
      const placeable = editor.canPlacePageControl();
      for (const id of ['#pg-colbreak', '#pg-colsplit']) if ($(id)) $(id).disabled = !placeable;
    },
  };
}
