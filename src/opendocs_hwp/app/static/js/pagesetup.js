// 편집 용지 (F7), 구역 나누기 (Alt+Shift+Enter), 새 번호로 시작 and 감추기.
//
// Page setup edits the model's `sections[k].page` (see app/sections.py); the layout re-paginates at once
// because the page definition is part of the document. A section break splits the section at the caret: the
// text after it becomes a new section (`tmp`) whose first paragraph starts with new `secd`/`cold` items that
// copy the source section's (`from`). 새 번호로 시작 (`newNum`) and 감추기 (`pageHiding`) are new controls at the
// caret, drawn by layout.js (page numbers restart there, header/footer/page number/border/fill left out).
// Installed on the Editor prototype (installPageSetup); the UI is set up by setupPageUi.

import * as M from './model.js';
import * as U from './units.js';
import { TEXT_DIRS, textDirOf } from './textdir.js';

// Lengths in the dialogs are shown in the unit of 환경 설정 (js/units.js; mm unless changed): the names keep their old spelling.
export const mmOf = U.fromUnits;
export const unitsOf = U.toUnits;

// Paper sizes in HWPUNIT (portrait: width, height) as 한글 lists them.
export const PAPERS = [
  ['A4', 59528, 84188], ['A3', 84188, 119055], ['A5', 41953, 59528], ['B4', 72850, 103181], ['B5', 51591, 72850],
  ['Letter', 61200, 79200], ['Legal', 61200, 100800],
];
export const BINDINGS = [['LEFT_ONLY', '한쪽 편집'], ['LEFT_RIGHT', '맞쪽 편집'], ['TOP_BOTTOM', '위로 넘기기']];
export const NEW_NUMBER_TYPES = [['PAGE', '쪽 번호'], ['FOOTNOTE', '각주 번호'], ['ENDNOTE', '미주 번호'],
  ['PICTURE', '그림 번호'], ['TABLE', '표 번호'], ['EQUATION', '수식 번호']];
export const HIDE_ITEMS = [['header', '머리말'], ['footer', '꼬리말'], ['masterPage', '바탕쪽'], ['border', '테두리'],
  ['fill', '배경'], ['pageNum', '쪽 번호']];
const MIN_BODY = 1000;

export function paperOf(page) {
  const lo = Math.min(page.width, page.height);
  const hi = Math.max(page.width, page.height);
  const hit = PAPERS.find(([, w, h]) => Math.abs(w - lo) <= 3 && Math.abs(h - hi) <= 3);
  return hit ? hit[0] : 'custom';
}

// The HWPUNIT value of a field shown in mm: a value that is still what the field showed keeps its exact
// HWPUNIT (the dialog rounds to 0.1 mm), any other is converted.
function exact(mm, ...known) {
  const hit = known.find(u => u !== undefined && mmOf(u) === Number(mm));
  return hit ?? unitsOf(mm);
}

// A page definition from the dialog's values (mm); an error text when it cannot be.
export function pageFromForm(v, base) {
  const lo = Math.min(v.width, v.height);
  const hi = Math.max(v.width, v.height);
  const sizes = [base.width, base.height, ...PAPERS.flatMap(([, w, h]) => [w, h])];
  const page = {
    ...base, width: exact(lo, ...sizes), height: exact(hi, ...sizes), landscape: v.orient === 'landscape', binding: v.binding,
    top: exact(v.top, base.top), bottom: exact(v.bottom, base.bottom), left: exact(v.left, base.left),
    right: exact(v.right, base.right), header: exact(v.header, base.header), footer: exact(v.footer, base.footer),
    gutter: exact(v.gutter, base.gutter),
  };
  for (const [k, val] of Object.entries(page)) {
    if (typeof val === 'number' && !Number.isFinite(val)) return { error: '숫자를 입력하세요.' };
    if (typeof val === 'number' && val < 0) return { error: '여백은 0 이상이어야 합니다.' };
  }
  if (page.width < 5000 || page.height < 5000) return { error: '용지 크기가 너무 작습니다.' };
  if (page.width > 1200000 || page.height > 1200000) return { error: '용지 크기가 너무 큽니다.' };
  const w = page.landscape ? page.height : page.width;
  const h = page.landscape ? page.width : page.height;
  if (w - page.left - page.right - page.gutter < MIN_BODY) return { error: '왼쪽·오른쪽·제본 여백이 너무 커서 글 쓸 자리가 없습니다.' };
  if (h - page.top - page.bottom - page.header - page.footer < MIN_BODY) return { error: '위·아래·머리말·꼬리말 여백이 너무 커서 글 쓸 자리가 없습니다.' };
  return { page };
}

const methods = {
  // The section the caret is in (0 outside the body too: headers and notes belong to their section).
  pageSection() {
    return M.indexOf(this.doc).lists.get(this.sel.focus.list)?.sec ?? 0;
  },

  currentPage() {
    return this.doc.sections[this.pageSection()].page;
  },

  // Set the page definition of the caret's section, or of every section. The pages are laid out again.
  // `textDir`: the 글자 방향 of the section ('' horizontal, else js/vertical.js), null to leave it.
  // `textDirHead`: header, footer and page number turned too (only with 세로쓰기), null to leave it.
  setPage(changes, all = false, grid = null, textDir = null, textDirHead = null) {
    const si = this.pageSection();
    const turned = s => (textDir !== null && textDirOf(s) !== textDir) || (textDirHead !== null && !!s.textDirHead !== textDirHead);
    const sections = this.doc.sections.map((s, i) => (all || i === si
      ? { ...s, page: { ...s.page, ...changes }, ...(grid ? { grid: { ...(s.grid || {}), ...grid } } : {}),
        ...(turned(s) ? { textDir: textDir ?? s.textDir ?? '', textDirHead: textDirHead ?? !!s.textDirHead, paragraphs: s.paragraphs.map(p => ({ ...p, lines: null })) } : {}) } : s));
    this.commit({ ...this.doc, sections }, this.sel);
    return true;
  },

  // 구역 나누기: the text after the caret becomes a new section that starts on a new page. Only in the body.
  breakSection() {
    const info = M.indexOf(this.doc).lists.get(this.sel.focus.list);
    if (!info || info.parent || info.zone !== 'body') return false;
    const { doc, pos } = this.withoutSelection(false);
    const si = M.indexOf(doc).lists.get(pos.list).sec;
    const sec = doc.sections[si];
    const paras = sec.paragraphs;
    const p = paras[pos.para];
    const off = M.canonical(p, pos.off);
    let before;
    let first;
    if (off <= M.canonical(p, 0) && pos.para > 0) {
      before = paras.slice(0, pos.para);
      first = p;
    } else {
      const [a, b] = M.splitPara(p, off);
      before = [...paras.slice(0, pos.para), a];
      first = b;
    }
    const rest = paras.slice(pos.para + 1);
    const lead = paras[0].items.filter(it => !('t' in it));
    const secd = lead.find(it => it.kind === 'secd');
    const cold = lead.find(it => it.kind === 'cold');
    if (!secd) return false;
    const ref = it => (typeof it.c === 'string' && it.c.startsWith('~') ? it.c.slice(1) : it.c);
    const items = [];
    const tmpD = M.newTmp();
    items.push({ tmp: tmpD, c: `~${tmpD}`, cs: secd.cs, kind: 'secd', from: ref(secd) });
    if (cold) {
      const tmpC = M.newTmp();
      items.push({ tmp: tmpC, c: `~${tmpC}`, cs: cold.cs, kind: 'cold', from: ref(cold), cols: cold.cols });
    }
    const head = { ...first, items: [...items, ...first.items] };
    const created = {
      tmp: M.newTmp(), page: { ...sec.page }, tabStop: sec.tabStop, outline: sec.outline, pageStart: 0,
      ...(sec.pageBorder ? { pageBorder: sec.pageBorder } : {}),
      ...(sec.lineNumbers ? { lineNumbers: { ...sec.lineNumbers } } : {}), paragraphs: [head, ...rest],
    };
    const sections = [...doc.sections.slice(0, si), { ...sec, paragraphs: before }, created, ...doc.sections.slice(si + 1)];
    const caret = { list: `s${si + 1}`, para: 0, off: M.canonical(head, 0) };
    this.commit({ ...doc, sections }, { anchor: caret, focus: caret });
    return true;
  },

  // The newNum/pageHiding items of the paragraph at the caret: [{index, item}].
  pageControlsHere(kind, match = () => true) {
    const p = this.para(this.sel.focus);
    const out = [];
    p.items.forEach((item, index) => { if (!('t' in item) && item.kind === kind && match(item)) out.push({ index, item }); });
    return out;
  },

  // Only paragraphs of a section's own body can hold them (the server refuses other places).
  canPlacePageControl() {
    const info = M.indexOf(this.doc).lists.get(this.sel.focus.list);
    return !!info && !info.parent && info.zone === 'body';
  },

  // Put a `newNum` / `pageHiding` control at the caret (replacing the one of that kind already in the paragraph).
  putPageControl(kind, fields, match = () => true) {
    if (!this.canPlacePageControl()) return false;
    const { doc, pos } = this.withoutSelection(false);
    const p = M.paraAt(doc, pos);
    const tmp = M.newTmp();
    const item = { tmp, c: `~${tmp}`, cs: this.typingShape(doc, pos), kind, ...fields };
    const at = p.items.findIndex(it => !('t' in it) && it.kind === kind && match(it));
    if (at >= 0) {
      const items = p.items.slice();
      items[at] = { ...item, cs: p.items[at].cs };
      const np = { ...p, items };
      this.commit(M.withPara(doc, pos.list, pos.para, np), { anchor: pos, focus: pos });
    } else {
      const r = M.insertChunks(doc, pos, [[item]]);
      this.commit(r.doc, { anchor: r.pos, focus: r.pos });
    }
    return true;
  },

  removePageControl(kind, match = () => true) {
    const found = this.pageControlsHere(kind, match);
    if (!found.length) return false;
    const pos = this.sel.focus;
    const p = this.para(pos);
    const gone = new Set(found.map(f => f.index));
    const before = found.filter(f => M.offsetOfItem(p, f.index) < pos.off).length;
    const np = { ...p, items: p.items.filter((_, i) => !gone.has(i)) };
    const at = { ...pos, off: Math.max(pos.off - before, 0) };
    this.commit(M.withPara(this.doc, pos.list, pos.para, np), { anchor: at, focus: at });
    return true;
  },

  insertNewNumber(numType, number) {
    return this.putPageControl('newNum', { numType, number }, it => it.numType === numType);
  },

  insertPageHiding(hide) {
    return this.putPageControl('pageHiding', { hide: { ...hide } });
  },
};

export function installPageSetup(Editor) {
  Object.assign(Editor.prototype, methods);
}

// ------------------------------------------------------------------- UI --

export const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (v === true) el.setAttribute(k, '');
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids) el.append(kid);
  return el;
};
export const select = (id, options, value) => {
  const s = h('select', { id });
  for (const [v, label] of options) s.append(h('option', { value: v, text: label }));
  s.value = value;
  return s;
};
export const number = (id, value, { min, max, step = 1 } = {}) => h('input', { id, type: 'number', value: String(value), min, max, step, class: 'num' });
export const row = (label, ...controls) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);

// A modal dialog in the style of 글자/문단 모양. `buttons`: extra [id, label, handler(dlg)] buttons.
export function openDialog(editor, { id, title, rows, okLabel = '설정', onApply, extra = [], note = null }) {
  document.getElementById(id)?.remove();
  const dlg = h('dialog', { id, class: 'fmt-dialog' });
  const error = h('div', { class: 'dlg-error', id: `${id}-error`, role: 'alert' });
  const buttons = h('div', { class: 'buttons' }, h('button', { type: 'button', id: `${id}-cancel`, text: '취소' }));
  for (const [bid, label, fn] of extra) {
    const b = h('button', { type: 'button', id: bid, text: label });
    b.addEventListener('click', () => { fn(dlg); dlg.close(); });
    buttons.append(b);
  }
  buttons.append(h('button', { type: 'submit', id: `${id}-ok`, class: 'primary', text: okLabel }));
  const form = h('form', { method: 'dialog' }, h('h2', { text: title }), h('div', { class: 'grid' }, ...rows), note || '', error, buttons);
  dlg.append(form);
  document.body.append(dlg);
  form.addEventListener('submit', e => {
    e.preventDefault();
    const problem = onApply(dlg);
    if (problem) error.textContent = problem;
    else dlg.close();
  });
  dlg.querySelector(`#${id}-cancel`).addEventListener('click', () => dlg.close());
  dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
  dlg.showModal();
  dlg.querySelector('input, select')?.focus();
  return dlg;
}

export function openPageSetupDialog(editor) {
  const si = editor.pageSection();
  const cur = editor.doc.sections[si].page;
  const portrait = !cur.landscape;
  const shown = () => (cur.landscape ? [Math.max(cur.width, cur.height), Math.min(cur.width, cur.height)]
    : [Math.min(cur.width, cur.height), Math.max(cur.width, cur.height)]);
  const [w0, h0] = shown();
  const grid0 = editor.doc.sections[si].grid || { line: 0, char: 0, wonggoji: false };
  const mm = (id, units) => number(id, mmOf(units), { min: 0, max: 5000, step: U.step() });
  const rows = [
    row('용지 종류', select('ps-paper', [...PAPERS.map(([n]) => [n, n]), ['custom', '사용자 정의']], paperOf(cur))),
    row('용지 방향', select('ps-orient', [['portrait', '세로'], ['landscape', '가로']], portrait ? 'portrait' : 'landscape')),
    row(U.tr('너비 (mm)'), mm('ps-width', w0)),
    row(U.tr('높이 (mm)'), mm('ps-height', h0)),
    row(U.tr('위쪽 (mm)'), mm('ps-top', cur.top)),
    row(U.tr('아래쪽 (mm)'), mm('ps-bottom', cur.bottom)),
    row(U.tr('왼쪽 (mm)'), mm('ps-left', cur.left)),
    row(U.tr('오른쪽 (mm)'), mm('ps-right', cur.right)),
    row(U.tr('머리말 (mm)'), mm('ps-header', cur.header)),
    row(U.tr('꼬리말 (mm)'), mm('ps-footer', cur.footer)),
    row(U.tr('제본 (mm)'), mm('ps-gutter', cur.gutter)),
    row('제본 방식', select('ps-binding', BINDINGS, cur.binding || 'LEFT_ONLY')),
    row(U.tr('줄 격자 (mm, 0 = 쓰지 않음)'), mm('ps-linegrid', grid0.line || 0)),
    row(U.tr('글자 격자 (mm, 0 = 쓰지 않음)'), mm('ps-chargrid', grid0.char || 0)),
    row('원고지 정서법', h('input', { id: 'ps-wonggoji', type: 'checkbox', checked: !!grid0.wonggoji })),
    row('글자 방향', select('ps-textdir', TEXT_DIRS, textDirOf(editor.doc.sections[si].textDir))),
    row('', h('label', { class: 'inline' }, h('input', { id: 'ps-texthead', type: 'checkbox', checked: !!editor.doc.sections[si].textDirHead }),
      ' 머리말/꼬리말도 세로로 (세로쓰기)')),
    row('적용 범위', select('ps-scope', [['section', `현재 구역 (${si + 1}구역)`], ['all', '문서 전체']], 'section')),
  ];
  if (editor.doc.format === 'hwp' || editor.fileFormat === 'hwp') {
    rows.push(h('div', { class: 'info', id: 'ps-textdir-hwp', text: '구역 세로쓰기는 HWP 5.0 규격대로 적지만 한글 뷰어에서는 가로로 보입니다. 세로로 쓰려면 HWPX로 저장하세요.' }));
  }
  const dlg = openDialog(editor, {
    id: 'page-dialog', title: '편집 용지', rows, okLabel: '설정',
    onApply: d => {
      const q = id => d.querySelector(`#${id}`);
      const v = {
        width: Number(q('ps-width').value), height: Number(q('ps-height').value), orient: q('ps-orient').value,
        binding: q('ps-binding').value,
      };
      for (const k of ['top', 'bottom', 'left', 'right', 'header', 'footer', 'gutter']) v[k] = Number(q(`ps-${k}`).value);
      const r = pageFromForm(v, cur);
      if (r.error) return r.error;
      const gl = Number(q('ps-linegrid').value);
      const gc = Number(q('ps-chargrid').value);
      if (!(gl >= 0 && gc >= 0 && unitsOf(gl) < 200 * 7200 / 25.4 && unitsOf(gc) < 200 * 7200 / 25.4)) return '격자 간격은 0 이상 200 mm 미만이어야 합니다.';
      const grid = { line: exact(gl, grid0.line), char: exact(gc, grid0.char), wonggoji: q('ps-wonggoji').checked };
      const all = q('ps-scope').value === 'all';
      // (a direction that was not touched leaves the other sections' own)
      const dir = q('ps-textdir').value;
      const head = q('ps-texthead').checked;
      editor.setPage(r.page, all, grid, dir === textDirOf(editor.doc.sections[si].textDir) ? null : dir,
        head === !!editor.doc.sections[si].textDirHead ? null : head);
      return null;
    },
  });
  const q = id => dlg.querySelector(`#${id}`);
  const wide = () => q('ps-orient').value === 'landscape';
  const sizeOf = name => PAPERS.find(([n]) => n === name);
  // choosing a paper fills the size (in the chosen orientation); editing the size or the orientation follows
  q('ps-paper').addEventListener('change', () => {
    const paper = sizeOf(q('ps-paper').value);
    if (!paper) return;
    const [, pw, ph] = paper;
    q('ps-width').value = String(mmOf(wide() ? ph : pw));
    q('ps-height').value = String(mmOf(wide() ? pw : ph));
  });
  q('ps-orient').addEventListener('change', () => {
    const w = Number(q('ps-width').value);
    const hh = Number(q('ps-height').value);
    const lo = Math.min(w, hh);
    const hi = Math.max(w, hh);
    q('ps-width').value = String(wide() ? hi : lo);
    q('ps-height').value = String(wide() ? lo : hi);
  });
  const sync = () => {
    const lo = Math.min(Number(q('ps-width').value), Number(q('ps-height').value));
    const hi = Math.max(Number(q('ps-width').value), Number(q('ps-height').value));
    q('ps-paper').value = paperOf({ width: unitsOf(lo), height: unitsOf(hi) });
  };
  q('ps-width').addEventListener('input', sync);
  q('ps-height').addEventListener('input', sync);
  return dlg;
}

export function openNewNumberDialog(editor) {
  const here = editor.pageControlsHere('newNum');
  const cur = here[0]?.item;
  const dlg = openDialog(editor, {
    id: 'newnum-dialog', title: '새 번호로 시작', okLabel: '넣기',
    rows: [
      row('번호 종류', select('nn-type', NEW_NUMBER_TYPES, cur?.numType || 'PAGE')),
      row('시작 번호', number('nn-number', cur?.number ?? 1, { min: 0, max: 65535 })),
    ],
    extra: here.length ? [['nn-remove', '지우기', () => editor.removePageControl('newNum')]] : [],
    onApply: d => {
      const n = Math.round(Number(d.querySelector('#nn-number').value));
      if (!Number.isFinite(n) || n < 0 || n > 65535) return '시작 번호는 0에서 65535 사이여야 합니다.';
      if (!editor.insertNewNumber(d.querySelector('#nn-type').value, n)) return '문단 본문에서만 넣을 수 있습니다 (표·머리말·각주 안은 안 됩니다).';
      return null;
    },
  });
  const type = dlg.querySelector('#nn-type');
  type.addEventListener('change', () => {
    const same = editor.pageControlsHere('newNum', it => it.numType === type.value)[0];
    if (same) dlg.querySelector('#nn-number').value = String(same.item.number);
  });
  return dlg;
}

export function openHideDialog(editor) {
  const here = editor.pageControlsHere('pageHiding');
  const cur = here[0]?.item.hide || {};
  return openDialog(editor, {
    id: 'hide-dialog', title: '감추기', okLabel: '넣기',
    rows: [row('이 쪽에서 감출 것', h('span', { class: 'checks' }, ...HIDE_ITEMS.map(([k, label]) =>
      h('label', { class: 'inline' }, h('input', { id: `hide-${k}`, type: 'checkbox', checked: !!cur[k] }), ` ${label}`))))],
    extra: here.length ? [['hide-remove', '지우기', () => editor.removePageControl('pageHiding')]] : [],
    onApply: d => {
      const hide = Object.fromEntries(HIDE_ITEMS.map(([k]) => [k, d.querySelector(`#hide-${k}`).checked]));
      if (!Object.values(hide).some(Boolean)) return '감출 것을 하나 이상 고르세요.';
      if (!editor.insertPageHiding(hide)) return '문단 본문에서만 넣을 수 있습니다 (표·머리말·각주 안은 안 됩니다).';
      return null;
    },
  });
}

// Buttons of the "쪽" toolbar and the keys F7 (편집 용지) and Alt+Shift+Enter (구역 나누기).
export function setupPageUi({ editor, toast, $ }) {
  const sectionBreak = () => {
    if (!editor.breakSection()) toast('구역 나누기는 본문에서만 할 수 있습니다 (표·머리말·각주 안은 안 됩니다).', 'error');
  };
  const buttons = {
    '#pg-setup': () => openPageSetupDialog(editor),
    '#pg-section': sectionBreak,
    '#pg-newnum': () => openNewNumberDialog(editor),
    '#pg-hide': () => openHideDialog(editor),
  };
  for (const [id, fn] of Object.entries(buttons)) {
    const el = $(id);
    el.addEventListener('mousedown', e => e.preventDefault());
    el.addEventListener('click', () => { fn(); if (!document.querySelector('dialog[open]')) editor.focus(); });
  }
  // keys, before the editor's own handler (capture phase on the input)
  editor.input.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'F7' && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey) {
      e.preventDefault();
      e.stopImmediatePropagation();
      openPageSetupDialog(editor);
    } else if (e.key === 'Enter' && e.altKey && e.shiftKey && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      e.stopImmediatePropagation();
      sectionBreak();
    }
  }, true);
  return {
    refresh() {
      const placeable = editor.canPlacePageControl();
      for (const id of ['#pg-section', '#pg-newnum', '#pg-hide']) $(id).disabled = !placeable;
    },
  };
}
