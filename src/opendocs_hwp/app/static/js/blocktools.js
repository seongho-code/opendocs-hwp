// 도구 > 문단 정렬, 블록 계산. The pure parts are in blocklib.js.

import * as M from './model.js';
import { open as openDialog, h, row, select, number } from './dlgkit.js';
import { sortOrder, calcNumbers, formatNumber } from './blocklib.js';

const paraText = p => M.textOf(p, 0, M.paraLen(p), true);

// The paragraphs a selection covers: [first, last] in its list, a last paragraph with nothing selected in it excluded.
export function selectedRange(editor) {
  const [s, e] = M.orderedSel(editor.sel);
  let last = e.para;
  if (last > s.para && e.off <= M.canonical(M.paraAt(editor.doc, e), 0) && !editor.cellSel) last -= 1;
  return { list: s.list, from: s.para, to: last };
}

// Sort the selected paragraphs by text, each keeping its own formatting and controls. One undo step.
// Returns null, or a message when it cannot.
export function sortParagraphs(editor, opts) {
  if (editor.cellSel) return '셀 블록은 표 > 블록 정렬을 쓰세요.';
  const { list, from, to } = selectedRange(editor);
  if (to <= from) return '두 문단 이상을 블록으로 지정하세요.';
  const paras = M.paragraphsOf(editor.doc, list);
  const block = paras.slice(from, to + 1);
  const order = sortOrder(block.map(paraText), opts);
  if (order.every((v, i) => v === i)) return null;
  const next = paras.slice();
  order.forEach((src, k) => { next[from + k] = block[src]; });
  const last = next[to];
  editor.commit(M.withList(editor.doc, list, next), {
    anchor: { list, para: from, off: 0 }, focus: { list, para: to, off: M.paraLen(last) } });
  return null;
}

// The text of the selected block (a selection spans one list); '' for a cell block.
export function selectedText(editor) {
  if (editor.cellSel || M.collapsed(editor.sel)) return '';
  return editor.selectedFragment().text;
}

const NAMES = [['sum', '합계'], ['avg', '평균'], ['count', '개수'], ['min', '최솟값'], ['max', '최댓값']];

export function blockResult(text) {
  const r = calcNumbers(text);
  const f = v => formatNumber(v, r.commas);
  return { ...r, text: { sum: f(r.sum), avg: f(r.avg), count: String(r.count), min: f(r.min), max: f(r.max) } };
}

// Put `text` after the selected block (the caret goes behind it).
export function insertAfterBlock(editor, text) {
  const [, e] = M.orderedSel(editor.sel);
  editor.setSel(e);
  editor.insertText(text);
}

export function openSortDialog(editor, { toast }) {
  const dir = select('sort-dir', [['asc', '오름차순 (가나다)'], ['desc', '내림차순']], 'asc');
  const by = select('sort-by', [['line', '줄 전체'], ['field', '필드']], 'line');
  const field = number('sort-field', 1, { min: 1, max: 99 });
  const sep = select('sort-sep', [['tab', '탭'], ['comma', '쉼표'], ['space', '공백']], 'tab');
  const numeric = h('input', { id: 'sort-numeric', type: 'checkbox' });
  const sync = () => { field.disabled = sep.disabled = by.value !== 'field'; };
  by.addEventListener('change', sync);
  openDialog(editor, {
    id: 'sort-dialog', title: '문단 정렬', okLabel: '정렬',
    rows: [row('순서', dir), row('기준', by), row('필드 번호', field), row('구분 문자', sep),
      row('숫자는 크기 순', numeric)],
    onApply: () => {
      const msg = sortParagraphs(editor, { descending: dir.value === 'desc', numeric: numeric.checked, by: by.value,
        field: Math.max(1, Math.floor(Number(field.value)) || 1), sep: sep.value });
      if (!msg) toast('문단을 정렬했습니다.');
      return msg;
    },
  });
  sync();
}

export function openCalcDialog(editor, { toast }) {
  const text = selectedText(editor);
  if (!text) { toast(editor.cellSel ? '셀 블록은 표 > 블록 합계를 쓰세요.' : '계산할 글을 블록으로 지정하세요.', 'error'); return; }
  const r = blockResult(text);
  const out = h('div', { id: 'calc-result', class: 'calc-result' },
    ...NAMES.map(([k, label]) => h('div', { class: 'calc-line', 'data-k': k }, h('span', { class: 'lbl', text: `${label}  ` }), h('b', { text: r.text[k] }))));
  const which = select('calc-which', [...NAMES.map(([k, label]) => [k, label]), ['all', '합계·평균·개수 한 줄']], 'sum');
  const status = h('div', { class: 'info', id: 'calc-note', text: r.count ? `숫자 ${r.count}개를 찾았습니다.` : '블록에서 숫자를 찾지 못했습니다.' });
  const value = () => (which.value === 'all'
    ? `합계 ${r.text.sum}, 평균 ${r.text.avg}, 개수 ${r.text.count}` : r.text[which.value]);
  const copy = h('button', { type: 'button', id: 'calc-copy', text: '복사' });
  copy.addEventListener('click', () => {
    const v = value();
    editor.calcClipboard = v;
    Promise.resolve(navigator.clipboard?.writeText(v)).then(() => toast('복사했습니다.'), () => toast('복사했습니다.'));
  });
  openDialog(editor, {
    id: 'calc-dialog', title: '블록 계산', okLabel: '캐럿에 넣기',
    rows: [out, status, row('넣을 값', which, copy)],
    onApply: () => {
      if (!r.count) return '넣을 값이 없습니다.';
      insertAfterBlock(editor, value());
      return null;
    },
  });
}

export function defineBlockToolCommands(registry, app) {
  const { toast } = app;
  const can = ctx => !ctx.editor.readOnly && !ctx.editor.previewing;
  registry.define([
    { id: 'tools.sortparas', label: '문단 정렬', noRibbon: true, menuLabel: '문단 정렬…',
      tip: '선택한 문단을 글자 순(가나다)으로 정렬합니다. 표의 줄은 표 > 블록 정렬',
      icon: '<path d="M4 5h8 M4 9h6 M4 13h4 M15 4v11 M12.5 12.5L15 15l2.5-2.5"/>',
      run: ({ editor }) => openSortDialog(editor, { toast }), enabled: can, keepFocus: true },
    { id: 'tools.blockcalc', label: '블록 계산', noRibbon: true, menuLabel: '블록 계산…',
      tip: '선택한 글 속 숫자의 합계, 평균, 개수를 구합니다',
      icon: '<path d="M4 4h12v12H4z M7 8h6 M7 12h6 M10 6v8"/>',
      run: ({ editor }) => openCalcDialog(editor, { toast }), enabled: can, keepFocus: true },
  ]);
}
