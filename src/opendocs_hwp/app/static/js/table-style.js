// Table features of round 3 in the editor: 표 마당 (style presets), 표 자동 채우기, 표 뒤집기 / 행·열 바꾸기, 자릿점과 소수점
// 자리 맞춤, 표로 차트 만들기. The pure parts (the presets, the series, the turning, the number text, the chart data) are in
// tables3.js; this file puts the results into the document in one undo step each, and has the dialogs and the commands.

import * as M from './model.js';
import * as T from './tables.js';
import * as X from './tables3.js';
import { h, row, select, number, open as openDialog } from './dlgkit.js';
import { defaultChart, newChartItem } from './chart.js';
import { inventory, newTableId } from './chartlink.js';

export const LISTS_KEY = 'opendocs-hwp.fillLists';
const BODY = /^s\d+$/;

// ---------------------------------------------------------- user lists --

export function loadFillLists() {
  try {
    const raw = JSON.parse(localStorage.getItem(LISTS_KEY) || '[]');
    if (!Array.isArray(raw)) return [];
    return raw.filter(l => Array.isArray(l) && l.length >= 2 && l.length <= X.LIST_LIMITS.items && l.every(s => typeof s === 'string' && s && s.length <= X.LIST_LIMITS.text))
      .slice(0, X.LIST_LIMITS.lists);
  } catch (err) {
    return [];
  }
}

export function saveFillLists(lists) {
  try {
    localStorage.setItem(LISTS_KEY, JSON.stringify(lists));
    return true;
  } catch (err) {
    return false;
  }
}

// ------------------------------------------------------------ the editor --

const methods = {
  // The document with `table` in place of the one at `parent`; the paragraph of the table forgets its saved lines when
  // `lines` (the size or the cells moved).
  withTableAt(parent, table, lines) {
    const paras = M.paragraphsOf(this.doc, parent.list).slice();
    const p = paras[parent.para];
    const items = p.items.slice();
    items[parent.item] = table;
    paras[parent.para] = { ...p, items, ...(lines ? { lines: null } : {}) };
    return M.withList(this.doc, parent.list, paras);
  },

  // 표 마당: the preset `id` with `opts` ({header, firstCol, lastRow, lastCol, bandRows, bandCols, text, accent}) written
  // into all the cells of the table (one undo step). Returns true or a message.
  applyTablePreset(id, opts) {
    const cr = this.cellRect();
    if (!cr) return '표 안에서만 쓸 수 있습니다.';
    const preset = X.PRESETS.find(p => p.id === id);
    if (!preset) return '알 수 없는 표 모양입니다.';
    const next = X.applyPreset(cr.table, preset, opts, this);
    if (next.lists.every((l, i) => l === cr.table.lists[i])) return '이미 이 모양입니다.';
    this.commitKeepBlock(this.withTableAt(cr.parent, next, false));
    return true;
  },

  // 표 자동 채우기 (see tables3.js fillPlan). Returns true or a message.
  fillTableSeries({ direction = 'auto', mode = 'empty' } = {}) {
    const cr = this.cellRect();
    if (!cr) return '표 안에서만 쓸 수 있습니다.';
    if (!this.cellSel) return '채울 셀들을 블록(F5)으로 지정하세요.';
    const plan = X.fillPlan(cr.table, cr.rect, { direction, mode, lists: loadFillLists() });
    if (plan.error) return plan.error;
    this.commitKeepBlock(this.withTableAt(cr.parent, X.writeCells(cr.table, plan.writes), false));
    return true;
  },

  // 표 뒤집기 ('h' left <-> right, 'v' top <-> bottom) and 행/열 바꾸기 ('t'). The cell block, when there is one, is turned
  // by itself (contents and cell formatting swap); without it the whole table. Returns true or a message.
  turnTableCells(kind) {
    const cr = this.cellRect();
    if (!cr) return '표 안에서만 쓸 수 있습니다.';
    const res = X.turnTable(cr.table, kind, this.cellSel ? cr.rect : null, this);
    if (res.error) return res.error;
    const next = res.table;
    if (next.rows !== cr.table.rows || next.cols !== cr.table.cols) {
      const doc = this.withTableAt(cr.parent, next, true);
      const cell = T.cellAt(next, 0, 0);
      const pos = this.firstPos(`${next.c}:${T.listIndex(next, cell)}`, doc);
      this.cellSel = null;
      this.commit(doc, { anchor: pos, focus: pos });
      return true;
    }
    this.commitKeepBlock(this.withTableAt(cr.parent, next, res.geometry));
    return true;
  },

  // 자릿점 넣기/빼기 and 소수점 자리 맞춤 on the cells of the block (or the caret cell). Returns true or a message.
  formatTableNumbers({ commas = null, decimals = null } = {}) {
    const cr = this.cellRect();
    if (!cr) return '표 안에서만 쓸 수 있습니다.';
    if (commas === null && decimals === null) return '바꿀 내용을 고르세요.';
    if (decimals !== null && !(Number.isInteger(decimals) && decimals >= 0 && decimals <= 15)) return '소수점 아래 자리는 0에서 15까지입니다.';
    const cells = T.cellsIn(cr.table, cr.rect);
    const plan = X.numberFormatPlan(cells, { commas, decimals });
    if (!plan.numbers) return '고른 셀에 숫자가 없습니다.';
    if (!plan.writes.length) return plan.skipped ? '글자 모양이 섞인 셀은 바꾸지 않았습니다.' : '이미 그 모양입니다.';
    this.commitKeepBlock(this.withTableAt(cr.parent, X.writeCells(cr.table, plan.writes), false));
    return true;
  },

  // The chart data of the table (or the block), or a message. Used before the dialog opens.
  tableChartData(opts = {}) {
    const cr = this.cellRect();
    if (!cr) return { error: '표 안에서만 쓸 수 있습니다.' };
    if (!BODY.test(cr.parent.list)) return { error: '본문에 있는 표에서만 차트를 만들 수 있습니다.' };
    return { cr, ...X.chartData(cr.table, this.cellSel ? cr.rect : null, opts) };
  },

  // 표로 차트 만들기: a chart of `type` ('col' | 'bar' | 'line' | 'pie') in a new paragraph right after the table's
  // paragraph, selected. {byRow}: the rows are the series. Returns true or a message.
  chartFromTable({ type = 'col', byRow = false, title = '', link = true } = {}) {
    const data = this.tableChartData({ byRow });
    if (data.error) return data.error;
    if (!['col', 'bar', 'line', 'pie'].includes(type)) return '알 수 없는 차트 종류입니다.';
    const { cr } = data;
    const chart = { ...defaultChart(type), title: String(title).slice(0, 200), categories: data.categories, series: data.series };
    if (type === 'pie') chart.series = chart.series.slice(0, 1);
    const paras = M.paragraphsOf(this.doc, cr.parent.list).slice();
    let p = paras[cr.parent.para];
    if (link) { // the chart follows the table: the table needs an id the files keep
      let tid = cr.table.tid;
      if (!tid) {
        tid = newTableId(new Set(inventory(this.doc).tables.map(t => t.tid)));
        const items = p.items.slice();
        items[cr.parent.item] = { ...items[cr.parent.item], tid };
        p = { ...p, items };
        paras[cr.parent.para] = p;
      }
      chart.link = { table: tid, ...data.range, byRow };
    }
    const item = newChartItem(p.ecs, chart);
    const made = { ps: p.ps, st: p.st, pageBreak: false, columnBreak: false, ecs: p.ecs, items: [item], tmp: M.newTmp() };
    paras.splice(cr.parent.para + 1, 0, made);
    const doc = M.withList(this.doc, cr.parent.list, paras);
    const at = { list: cr.parent.list, para: cr.parent.para + 1, off: 0 };
    this.cellSel = null;
    this.commit(doc, { anchor: at, focus: { ...at, off: 1 } });
    return true;
  },
};

// ---------------------------------------------------------------- dialogs --

const CSS_STYLE = { SOLID: 'solid', DOT: 'dashed', LONG_DASH: 'dashed', DASH: 'dotted', DOUBLE_SLIM: 'double', SLIM_THICK: 'double', THICK_SLIM: 'double' };
const cssLine = ln => {
  if (!ln || ln.type === 'NONE') return '0 none transparent';
  const style = CSS_STYLE[ln.type] || 'solid';
  const px = Math.max(Math.round(ln.width * 3.78), style === 'double' ? 3 : 1);
  return `${px}px ${style} ${ln.color}`;
};

// The little table of the 표 마당 dialog: `rows` x `cols` cells drawn from the preset (the same resolveStyle that applies it).
export function previewTable(preset, opts, rows, cols) {
  const st = X.resolveStyle(preset, opts, rows, cols);
  const table = h('table', { class: 'ts-sample', id: 'ts-sample' });
  for (let r = 0; r < rows; r++) {
    const tr = h('tr');
    for (let c = 0; c < cols; c++) {
      const { fill, bold } = st.cell(r, c);
      const td = h('td', { text: r === 0 ? `제목${c + 1}` : c === 0 ? `항목${r}` : String(r * 10 + c) });
      td.style.borderTop = cssLine(st.hEdge(r));
      td.style.borderBottom = cssLine(st.hEdge(r + 1));
      td.style.borderLeft = cssLine(st.vEdge(c));
      td.style.borderRight = cssLine(st.vEdge(c + 1));
      if (fill) td.style.background = fill;
      if (bold) td.style.fontWeight = 'bold';
      tr.append(td);
    }
    table.append(tr);
  }
  return table;
}

export function openTableStyleDialog(editor) {
  const cr = editor.cellRect();
  if (!cr) return null;
  const rows = Math.min(Math.max(cr.table.rows, 2), 7);
  const cols = Math.min(Math.max(cr.table.cols, 2), 6);
  const list = h('select', { id: 'ts-list', size: String(Math.min(X.PRESETS.length, 9)), class: 'ts-list', 'aria-label': '표 모양 목록' });
  for (const p of X.PRESETS) list.append(h('option', { value: p.id, text: p.name }));
  list.value = X.PRESETS[1].id;
  const boxes = {};
  const boxRow = h('div', { class: 'ts-opts' });
  for (const [k, label] of X.ROLES) {
    boxes[k] = h('input', { id: `ts-${k}`, type: 'checkbox' });
    boxRow.append(h('label', { class: 'inline' }, boxes[k], ` ${label}`));
  }
  const text = h('input', { id: 'ts-text', type: 'checkbox', checked: true });
  const accent = h('input', { id: 'ts-accent', type: 'color', value: X.DEFAULT_ACCENT });
  const desc = h('div', { class: 'info', id: 'ts-desc' });
  const view = h('div', { class: 'ts-view', id: 'ts-view' });
  const current = () => X.PRESETS.find(p => p.id === list.value);
  const opts = () => {
    const o = { text: text.checked, accent: accent.value };
    for (const [k] of X.ROLES) o[k] = boxes[k].checked;
    return o;
  };
  const draw = () => {
    const p = current();
    desc.textContent = p.desc;
    accent.disabled = !p.accent;
    view.replaceChildren(previewTable(p, opts(), rows, cols));
  };
  const reset = () => {
    const p = current();
    for (const [k] of X.ROLES) boxes[k].checked = p.on.includes(k);
    draw();
  };
  const extra = h('div', { class: 'ts-extra' }, view, desc,
    h('div', { class: 'info', text: '모양은 보통의 셀 테두리·배경·글자 모양으로 쓰입니다. 한 번에 되돌릴 수 있습니다.' }));
  const dlg = openDialog(editor, {
    id: 'tablestyle-dialog', title: '표 마당', okLabel: '적용', extra,
    rows: [row('모양', list), row('적용 부분', boxRow), row('강조색', accent), row('글자', h('label', { class: 'inline' }, text, ' 제목 줄 등을 굵게'))],
    onApply: () => {
      const r = editor.applyTablePreset(list.value, opts());
      return r === true ? '' : r;
    },
  });
  list.addEventListener('change', reset);
  dlg.addEventListener('change', e => { if (e.target !== list) draw(); });
  reset();
  return dlg;
}

export function openFillDialog(editor) {
  const cr = editor.cellRect();
  if (!cr) return null;
  const user = h('textarea', { id: 'fill-lists', rows: '4', class: 'fill-lists', spellcheck: 'false', placeholder: '소, 중, 대\n봄 여름 가을 겨울' });
  user.value = loadFillLists().map(l => l.join(', ')).join('\n');
  const only = h('input', { id: 'fill-empty', type: 'checkbox', checked: true });
  const dir = select('fill-dir', [['auto', '블록 모양에 맞춤'], ['down', '아래로'], ['right', '오른쪽으로']], 'auto');
  const dlg = openDialog(editor, {
    id: 'fill-dialog', title: '표 자동 채우기', okLabel: '채우기',
    rows: [
      row('방향', dir),
      row('채울 셀', h('label', { class: 'inline' }, only, ' 빈 셀만 채우기')),
      row('사용자 목록', user),
      h('p', { class: 'info', text: '블록의 첫째 줄(오른쪽으로 채울 때는 첫째 칸)의 처음 한두 칸이 시작값입니다. 숫자, 날짜, 요일·월·분기, 갑을병정, 가나다, ①②③, A B C, 로마 숫자, "1번"처럼 숫자가 든 글을 이어 채웁니다. 사용자 목록은 한 줄에 하나, 쉼표나 빈칸으로 나누며 이 브라우저에만 저장됩니다.' }),
    ],
    onApply: () => {
      const parsed = X.parseUserLists(user.value);
      if (parsed.error) return parsed.error;
      saveFillLists(parsed.lists);
      const r = editor.fillTableSeries({ direction: dir.value, mode: only.checked ? 'empty' : 'all' });
      return r === true ? '' : r;
    },
  });
  return dlg;
}

export function openNumberFormatDialog(editor) {
  const cr = editor.cellRect();
  if (!cr) return null;
  const commas = select('nf-commas', [['keep', '그대로'], ['add', '천 단위 쉼표 넣기'], ['remove', '천 단위 쉼표 빼기']], 'add');
  const use = h('input', { id: 'nf-use-dec', type: 'checkbox' });
  const dec = number('nf-dec', 2, { min: 0, max: 15 });
  dec.disabled = true;
  const dlg = openDialog(editor, {
    id: 'numfmt-dialog', title: '숫자 서식', okLabel: '적용',
    rows: [
      row('자릿점', commas),
      row('소수점', h('label', { class: 'inline' }, use, ' 아래 자리를 맞춤'), dec),
      h('p', { class: 'info', text: '고른 셀(셀 블록이 없으면 캐럿이 있는 셀)의 숫자만 바뀝니다. ₩, 괄호, 원·% 같은 단위는 그대로 둡니다.' }),
    ],
    onApply: () => {
      const r = editor.formatTableNumbers({ commas: commas.value === 'keep' ? null : commas.value, decimals: use.checked ? Number(dec.value) : null });
      return r === true ? '' : r;
    },
  });
  use.addEventListener('change', () => { dec.disabled = !use.checked; });
  return dlg;
}

// Returns true or a message (nothing opens when the table has nothing to chart).
export function openChartFromTableDialog(editor) {
  const data = editor.tableChartData();
  if (data.error) return data.error;
  const type = select('tc-type', [['col', '세로 막대'], ['bar', '가로 막대'], ['line', '꺾은선'], ['pie', '원형']], 'col');
  const by = select('tc-by', [['col', '열마다 한 계열'], ['row', '줄마다 한 계열']], 'col');
  const title = h('input', { id: 'tc-title', type: 'text', maxlength: '200', spellcheck: 'false', autocomplete: 'off' });
  const info = h('div', { class: 'info', id: 'tc-info' });
  const linked = h('input', { id: 'tc-link', type: 'checkbox' });
  linked.checked = true;
  const show = () => {
    const d = editor.tableChartData({ byRow: by.value === 'row' });
    const pie = type.value === 'pie';
    info.textContent = d.error ? d.error : `항목 ${d.categories.length}개, 계열 ${pie ? 1 : d.series.length}개${pie && d.series.length > 1 ? ' (원형은 첫 계열만 그립니다)' : ''}`;
  };
  const dlg = openDialog(editor, {
    id: 'tablechart-dialog', title: '표로 차트 만들기', okLabel: '만들기',
    rows: [row('종류', type), row('계열', by), row('제목', title), h('label', { class: 'row inline' }, linked, ' 표의 값이 바뀌면 차트도 바꾸기'),
      h('p', { class: 'info', text: '첫째 줄과 첫째 칸을 이름으로 쓰고, 나머지 숫자로 차트를 만들어 표 바로 뒤에 넣습니다. 셀 블록이 있으면 블록만 씁니다.' }), info],
    onApply: () => {
      const r = editor.chartFromTable({ type: type.value, byRow: by.value === 'row', title: title.value, link: linked.checked });
      return r === true ? '' : r;
    },
  });
  dlg.addEventListener('change', show);
  show();
  return true;
}

export function installTableStyle(Editor) {
  Object.assign(Editor.prototype, methods, {
    openTableStyleDialog() { return openTableStyleDialog(this); },
    openFillDialog() { return openFillDialog(this); },
    openNumberFormatDialog() { return openNumberFormatDialog(this); },
    openChartFromTable() { return openChartFromTableDialog(this); },
  });
}

// ---------------------------------------------------------------- commands --

const I = {
  style: '<path d="M3 4h14v12H3z M3 8h14 M8 4v12 M3 12h14"/><path d="M4 5h3v2H4z M9 9h3v2H9z" />',
  fill: '<path d="M4 4h12v12H4z M4 8h12 M4 12h12 M10 4v12 M6 6l1 1 M6 10l2 0 M6 14h3"/>',
  flipH: '<path d="M10 3v14 M7 6L3 15h4z M13 6l4 9h-4z"/>',
  flipV: '<path d="M3 10h14 M6 7l9-4v4z M6 13l9 4v-4z"/>',
  transpose: '<path d="M3 3h6v14 M3 3l14 14 M17 11v6h-6"/>',
  comma: '<path d="M4 15h2 M8 15h2 M12 15h2 M15 15h1 M4 6h12 M8 6v6 M12 6v6"/>',
  numfmt: '<path d="M4 14l2-2 M5 6h10 M7 9h6 M5 13h10"/>',
  chart: '<path d="M3 17h14 M3 3v14 M6 17v-6h3v6 M11 17V7h3v10"/>',
};

export function defineTableStyleCommands(registry, app) {
  const { toast } = app;
  const notice = r => { if (r !== true && r) toast(r, 'error'); };
  const inTable = ctx => ctx.ts.inTable;
  const block = ctx => !!ctx.ts.block;
  registry.define([
    { id: 'table.style', label: '표 마당', menuLabel: '표 마당…', tip: '표 마당: 미리 만든 선·음영·글자 모양을 표에 한 번에 씌웁니다', icon: I.style,
      run: ({ editor }) => editor.openTableStyleDialog(), enabled: inTable },
    { id: 'table.fill', label: '자동 채우기', menuLabel: '표 자동 채우기…', tip: '표 자동 채우기: 블록의 처음 값으로 숫자·날짜·요일 같은 연속값을 채웁니다 (셀 블록에서)', icon: I.fill,
      run: ({ editor }) => editor.openFillDialog(), enabled: block },
    { id: 'table.flipH', label: '좌우 뒤집기', menuLabel: '좌우로 뒤집기', tip: '표를(셀 블록이 있으면 블록을) 좌우로 뒤집기', icon: I.flipH, noRibbon: true,
      run: ({ editor }) => notice(editor.turnTableCells('h')), enabled: inTable },
    { id: 'table.flipV', label: '상하 뒤집기', menuLabel: '위아래로 뒤집기', tip: '표를(셀 블록이 있으면 블록을) 위아래로 뒤집기', icon: I.flipV, noRibbon: true,
      run: ({ editor }) => notice(editor.turnTableCells('v')), enabled: inTable },
    { id: 'table.transpose', label: '행/열 바꾸기', menuLabel: '행/열 바꾸기', tip: '표의 줄과 칸을 서로 바꾸기 (표 전체, 또는 줄·칸 수가 같은 블록)', icon: I.transpose, noRibbon: true,
      run: ({ editor }) => notice(editor.turnTableCells('t')), enabled: inTable },
    { id: 'table.comma', label: '자릿점 넣기', menuLabel: '자릿점 넣기 (천 단위 쉼표)', tip: '고른 셀의 숫자에 천 단위 쉼표 넣기', icon: I.comma, noRibbon: true,
      run: ({ editor }) => notice(editor.formatTableNumbers({ commas: 'add' })), enabled: inTable },
    { id: 'table.uncomma', label: '자릿점 빼기', menuLabel: '자릿점 빼기', tip: '고른 셀의 숫자에서 천 단위 쉼표 빼기', icon: I.comma, noRibbon: true,
      run: ({ editor }) => notice(editor.formatTableNumbers({ commas: 'remove' })), enabled: inTable },
    { id: 'table.numfmt', label: '숫자 서식', menuLabel: '숫자 서식…', tip: '숫자 서식: 자릿점과 소수점 아래 자리 맞춤', icon: I.numfmt, noRibbon: true,
      run: ({ editor }) => editor.openNumberFormatDialog(), enabled: inTable },
    { id: 'table.chart', label: '표로 차트', menuLabel: '표로 차트 만들기…', tip: '표로 차트 만들기: 첫째 줄·첫째 칸을 이름으로 쓰고 표 뒤에 차트를 넣습니다', icon: I.chart,
      run: ({ editor }) => notice(editor.openChartFromTable()), enabled: inTable },
  ]);
}
