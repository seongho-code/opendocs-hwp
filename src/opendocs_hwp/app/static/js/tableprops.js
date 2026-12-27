// The 표/셀 속성 dialog (P in a cell block, 오른쪽 단추 메뉴) and the small dialogs of the table commands (정렬,
// 줄/칸 개수, 문자열 ↔ 표). The changes go through `editor.applyTableProps` (table-ops.js) in one undo step.

import { h, select, number, row, open } from './dlgkit.js';
import { LINE_TYPES, WIDTHS } from './borders.js';
import * as T from './tables.js';
import * as U from './units.js';
import { TEXT_DIRS, textDirOf } from './textdir.js';

const mm = U.fromUnitsFine; // lengths in the dialog are in the unit of 환경 설정 (js/units.js)
const units = U.toUnits;
const num = (id, value, extra = {}) => h('input', { id, type: 'number', value: String(value), step: 'any', class: 'num', ...extra });

const WRAPS = [['TOP_AND_BOTTOM', '자리 차지'], ['SQUARE', '어울림'], ['BEHIND_TEXT', '글 뒤로'], ['IN_FRONT_OF_TEXT', '글 앞으로']];
const V_REL = [['PARA', '문단'], ['PAGE', '쪽'], ['PAPER', '종이']];
const H_REL = [['COLUMN', '단'], ['PARA', '문단'], ['PAGE', '쪽'], ['PAPER', '종이']];
const V_ALIGN = [['TOP', '위'], ['CENTER', '가운데'], ['BOTTOM', '아래']];
const H_ALIGN = [['LEFT', '왼쪽'], ['CENTER', '가운데'], ['RIGHT', '오른쪽']];
const BREAKS = [['CELL', '셀 단위로 나눔'], ['TABLE', '나눔'], ['NONE', '나누지 않음']];
const CELL_V = [['TOP', '위'], ['CENTER', '가운데'], ['BOTTOM', '아래']];
const NONE = { type: 'NONE', width: 0.1, color: '#000000' };
const nearestWidth = w => WIDTHS.reduce((a, b) => (Math.abs(b - w) < Math.abs(a - w) ? b : a), WIDTHS[1]);

function lineRow(id, label, s, { keep = false } = {}) {
  const types = keep ? [['', '(그대로)'], ...LINE_TYPES] : LINE_TYPES;
  const known = new Set(types.map(([v]) => v));
  const list = known.has(s.type) ? types : [...types, [s.type, s.type]];
  return row(label, select(`${id}-type`, list, keep ? '' : s.type),
    select(`${id}-width`, WIDTHS.map(w => [String(w), `${w} mm`]), String(nearestWidth(s.width))),
    h('input', { id: `${id}-color`, type: 'color', value: (s.color || '#000000').toLowerCase() }));
}

const readLine = (dlg, id) => {
  const type = dlg.querySelector(`#${id}-type`).value;
  if (type === 'NONE') return { type };
  return { type, width: Number(dlg.querySelector(`#${id}-width`).value), color: dlg.querySelector(`#${id}-color`).value.toUpperCase() };
};

const sameLine = (a, b) => a.type === b.type && (a.type === 'NONE' || (a.width === b.width && a.color.toUpperCase() === b.color.toUpperCase()));

const sideOf = (doc, cell, side) => {
  const s = doc.borderFills[cell.borderFill]?.sides?.[side];
  return s ? { type: s.type, width: nearestWidth(s.width), color: (s.color || '#000000').toUpperCase() } : { ...NONE };
};

export function openTableProps(editor) {
  const target = editor.propsTarget();
  if (!target) return null;
  const { table, rect, cells } = target;
  const doc = editor.doc;
  const g = T.gridOf(table);
  const anchor = g.owner[rect.r0][rect.c0];
  const one = cells.length === 1;
  const pos = table.pos || {};
  const inner = table.inMargin || [510, 510, 141, 141];
  const out = table.outMargin || [283, 283, 283, 283];
  const rowH = T.rowHeights(table);
  const cellH = rowH.slice(anchor.row, anchor.row + anchor.rowSpan).reduce((a, b) => a + b, 0);
  const init = {
    w: mm(table.width), h: mm(table.height), voff: mm(pos.vertOffset || 0), hoff: mm(pos.horzOffset || 0),
    om: out.map(mm), im: inner.map(mm), cw: mm(anchor.width), ch: mm(cellH),
    cm: (anchor.margin || inner).map(mm),
  };
  const bf = doc.borderFills[anchor.borderFill];
  const multiRows = rect.r1 > rect.r0;
  const multiCols = rect.c1 > rect.c0;

  const tableRows = [
    row(U.tr('너비 (mm)'), num('tp-w', init.w, { min: 0 })),
    row(U.tr('높이 (mm)'), num('tp-h', init.h, { min: 0 })),
    row('글자처럼 취급', h('input', { id: 'tp-inline', type: 'checkbox', checked: !!table.inline })),
    row('본문과의 배치', select('tp-wrap', WRAPS, pos.textWrap || 'TOP_AND_BOTTOM')),
    row('세로 위치', select('tp-vrel', V_REL, pos.vertRelTo || 'PARA'), select('tp-valign', V_ALIGN, pos.vertAlign || 'TOP')),
    row(U.tr('세로 간격 (mm)'), num('tp-voff', init.voff)),
    row('가로 위치', select('tp-hrel', H_REL, pos.horzRelTo || 'COLUMN'), select('tp-halign', H_ALIGN, pos.horzAlign || 'LEFT')),
    row(U.tr('가로 간격 (mm)'), num('tp-hoff', init.hoff)),
    row(U.tr('바깥 여백 (mm)'), h('span', { class: 'checks' }, ...['왼', '오', '위', '아래'].map((name, k) =>
      h('label', { class: 'inline' }, name, num(`tp-om${k}`, init.om[k], { min: 0, class: 'num small' }))))),
    row(U.tr('안 여백 (mm)'), h('span', { class: 'checks' }, ...['왼', '오', '위', '아래'].map((name, k) =>
      h('label', { class: 'inline' }, name, num(`tp-im${k}`, init.im[k], { min: 0, class: 'num small' }))))),
    row('쪽 경계에서', select('tp-break', BREAKS, table.pageBreak || 'CELL')),
    row('제목 줄', h('label', { class: 'inline' }, h('input', { id: 'tp-repeat', type: 'checkbox', checked: !!table.repeatHeader }), ' 자동으로 반복')),
  ];
  const cellRows = [
    h('p', { class: 'info', text: one ? '고른 셀 하나의 속성입니다.' : `고른 셀 ${cells.length}개에 같이 적용합니다.` }),
    row(U.tr('너비 (mm)'), num('tp-cw', init.cw, { min: 0, disabled: !one })),
    row(U.tr('높이 (mm)'), num('tp-ch', init.ch, { min: 0, disabled: !one })),
    row('안 여백', h('label', { class: 'inline' }, h('input', { id: 'tp-cm-own', type: 'checkbox', checked: !!anchor.margin }), ' 셀마다 지정')),
    row(U.tr('여백 (mm)'), h('span', { class: 'checks' }, ...['왼', '오', '위', '아래'].map((name, k) =>
      h('label', { class: 'inline' }, name, num(`tp-cm${k}`, init.cm[k], { min: 0, class: 'num small' }))))),
    row('세로 정렬', select('tp-cvalign', CELL_V, anchor.vAlign || 'TOP')),
    row('글자 방향', select('tp-cdir', TEXT_DIRS, textDirOf(anchor))),
    row('옵션', h('span', { class: 'checks' },
      h('label', { class: 'inline' }, h('input', { id: 'tp-oneline', type: 'checkbox', checked: !!anchor.oneLine }), ' 한 줄로 입력'),
      h('label', { class: 'inline' }, h('input', { id: 'tp-protect', type: 'checkbox', checked: !!anchor.protect }), ' 셀 보호'),
      h('label', { class: 'inline' }, h('input', { id: 'tp-header', type: 'checkbox', checked: !!anchor.header }), ' 제목 셀'))),
    row('필드 이름', h('input', { id: 'tp-name', type: 'text', value: anchor.name || '', disabled: !one, maxlength: '255' })),
  ];
  const outer = {
    top: sideOf(doc, anchor, 'top'), bottom: sideOf(doc, g.owner[rect.r1][rect.c0], 'bottom'),
    left: sideOf(doc, anchor, 'left'), right: sideOf(doc, g.owner[rect.r0][rect.c1], 'right'),
  };
  const diagLine = sideOf(doc, anchor, 'diagonal');
  const borderRows = [
    ...[['top', '위쪽'], ['bottom', '아래쪽'], ['left', '왼쪽'], ['right', '오른쪽']].map(([k, label]) => lineRow(`tp-b-${k}`, label, outer[k])),
  ];
  if (multiRows) borderRows.push(lineRow('tp-b-insideH', '안쪽 가로', NONE, { keep: true }));
  if (multiCols) borderRows.push(lineRow('tp-b-insideV', '안쪽 세로', NONE, { keep: true }));
  borderRows.push(
    row('대각선', h('span', { class: 'checks' },
      h('label', { class: 'inline' }, h('input', { id: 'tp-diag-slash', type: 'checkbox', checked: !!bf?.diag?.slash }), ' / 방향'),
      h('label', { class: 'inline' }, h('input', { id: 'tp-diag-back', type: 'checkbox', checked: !!bf?.diag?.backSlash }), ' \\ 방향'))),
    lineRow('tp-b-diag', '대각선 모양', diagLine.type === 'NONE' ? { ...diagLine, type: 'SOLID' } : diagLine),
  );
  const fillSolid = !bf || (!bf.gradient && !bf.image);
  const fillRows = [
    row('배경 색', h('input', { id: 'tp-fill', type: 'color', value: (bf?.fill || '#ffff99').toLowerCase(), disabled: !fillSolid }),
      h('label', { class: 'inline' }, h('input', { id: 'tp-fill-none', type: 'checkbox', checked: !bf?.fill, disabled: !fillSolid }), ' 없음')),
  ];
  if (!fillSolid) fillRows.push(h('p', { class: 'info', text: `이 셀의 배경은 ${bf.gradient ? '그러데이션' : '그림'}입니다. 여기서는 바꿀 수 없고 그대로 둡니다.` }));

  const dlg = open(editor, {
    id: 'tp-dialog', title: '표/셀 속성',
    tabs: [['표', tableRows], ['셀', cellRows], ['테두리', borderRows], ['배경', fillRows]],
    onApply: d => {
      const q = id => d.querySelector(`#${id}`);
      const diff = (id, was) => Number(q(id).value) !== was; // an untouched field keeps the file's exact value
      const val = id => units(q(id).value);
      const patch = {};
      // -- table --
      const tp = {};
      if (diff('tp-w', init.w)) tp.width = val('tp-w');
      if (diff('tp-h', init.h)) tp.height = val('tp-h');
      if (tp.width !== undefined && tp.width < 600) return '너비는 0.2 mm 이상이어야 합니다.';
      if (q('tp-inline').checked !== !!table.inline) tp.inline = q('tp-inline').checked;
      const p = {};
      const same = (id, was) => q(id).value === was;
      for (const [id, key, was] of [['tp-wrap', 'textWrap', pos.textWrap || 'TOP_AND_BOTTOM'], ['tp-vrel', 'vertRelTo', pos.vertRelTo || 'PARA'],
        ['tp-valign', 'vertAlign', pos.vertAlign || 'TOP'], ['tp-hrel', 'horzRelTo', pos.horzRelTo || 'COLUMN'],
        ['tp-halign', 'horzAlign', pos.horzAlign || 'LEFT']]) {
        if (!same(id, was)) p[key] = q(id).value;
      }
      if (diff('tp-voff', init.voff)) p.vertOffset = val('tp-voff');
      if (diff('tp-hoff', init.hoff)) p.horzOffset = val('tp-hoff');
      if (Object.keys(p).length) tp.pos = p;
      const margins = (prefix, was, now) => {
        if (![0, 1, 2, 3].some(k => diff(`${prefix}${k}`, now[k]))) return null;
        return [0, 1, 2, 3].map(k => (diff(`${prefix}${k}`, now[k]) ? Math.max(val(`${prefix}${k}`), 0) : was[k]));
      };
      const om = margins('tp-om', out, init.om);
      if (om) tp.outMargin = om;
      const im = margins('tp-im', inner, init.im);
      if (im) tp.inMargin = im;
      if (q('tp-break').value !== (table.pageBreak || 'CELL')) tp.pageBreak = q('tp-break').value;
      if (q('tp-repeat').checked !== !!table.repeatHeader) tp.repeatHeader = q('tp-repeat').checked;
      if (Object.keys(tp).length) patch.table = tp;
      // -- cells --
      const cp = {};
      if (q('tp-cvalign').value !== (anchor.vAlign || 'TOP')) cp.vAlign = q('tp-cvalign').value;
      if (q('tp-cdir').value !== textDirOf(anchor)) cp.textDir = q('tp-cdir').value;
      const own = q('tp-cm-own').checked;
      if (own !== !!anchor.margin || (own && [0, 1, 2, 3].some(k => diff(`tp-cm${k}`, init.cm[k])))) {
        cp.margin = own ? [0, 1, 2, 3].map(k => (diff(`tp-cm${k}`, init.cm[k]) ? Math.max(val(`tp-cm${k}`), 0) : (anchor.margin || inner)[k])) : null;
      }
      for (const [id, key] of [['tp-oneline', 'oneLine'], ['tp-protect', 'protect'], ['tp-header', 'header']]) {
        if (q(id).checked !== !!anchor[key]) cp[key] = q(id).checked;
      }
      if (!q('tp-name').disabled && q('tp-name').value !== (anchor.name || '')) cp.name = q('tp-name').value;
      if (Object.keys(cp).length) patch.cell = cp;
      if (one) {
        const size = {};
        if (diff('tp-cw', init.cw)) size.width = val('tp-cw');
        if (diff('tp-ch', init.ch)) size.height = val('tp-ch');
        if (size.width !== undefined && size.width < 200) return '셀 너비는 0.07 mm 이상이어야 합니다.';
        if (Object.keys(size).length) patch.cellSize = size;
      }
      // -- borders --
      const spec = {};
      for (const k of ['top', 'bottom', 'left', 'right']) {
        const now = readLine(d, `tp-b-${k}`);
        if (!sameLine(now, outer[k])) spec[k] = now;
      }
      for (const k of ['insideH', 'insideV']) {
        if (q(`tp-b-${k}-type`) && q(`tp-b-${k}-type`).value) spec[k] = readLine(d, `tp-b-${k}`);
      }
      const slash = q('tp-diag-slash').checked;
      const back = q('tp-diag-back').checked;
      const dline = readLine(d, 'tp-b-diag');
      const diag = {};
      if (slash !== !!bf?.diag?.slash) diag.slash = slash;
      if (back !== !!bf?.diag?.backSlash) diag.backSlash = back;
      if ((slash || back) && (!sameLine(dline, diagLine) || diag.slash || diag.backSlash)) diag.line = dline.type === 'NONE' ? { ...NONE, type: 'SOLID', width: 0.1 } : dline;
      if (Object.keys(diag).length) spec.diagonal = diag;
      if (Object.keys(spec).length) patch.borders = spec;
      // -- background --
      if (fillSolid) {
        const fill = q('tp-fill-none').checked ? null : q('tp-fill').value.toUpperCase();
        if ((fill || '') !== (bf?.fill || '').toUpperCase()) patch.fill = fill;
      }
      if (!Object.keys(patch).length) return '';
      const r = editor.applyTableProps(patch);
      return r === true ? '' : r;
    },
  });
  const q = id => dlg.querySelector(`#${id}`);
  const sync = () => {
    const inline = q('tp-inline').checked;
    for (const id of ['tp-wrap', 'tp-vrel', 'tp-valign', 'tp-voff', 'tp-hrel', 'tp-halign', 'tp-hoff']) q(id).disabled = inline;
    for (let k = 0; k < 4; k++) q(`tp-cm${k}`).disabled = !q('tp-cm-own').checked;
    for (const id of ['type', 'width', 'color']) q(`tp-b-diag-${id}`).disabled = !(q('tp-diag-slash').checked || q('tp-diag-back').checked);
  };
  dlg.addEventListener('change', sync);
  sync();
  return dlg;
}

// 정렬: the column to sort by, the order and numbers or text.
export function openSortDialog(editor, notify) {
  const t = editor.propsTarget();
  if (!t) return null;
  const options = [];
  for (let c = t.rect.c0; c <= t.rect.c1; c++) options.push([String(c), `${c - t.rect.c0 + 1}번째 칸`]);
  return open(editor, {
    id: 'sort-dialog', title: '표 정렬', okLabel: '정렬',
    rows: [
      row('기준 칸', select('sort-col', options, String(t.rect.c0))),
      row('순서', select('sort-order', [['asc', '오름차순'], ['desc', '내림차순']], 'asc')),
      row('값 종류', select('sort-kind', [['numeric', '숫자'], ['text', '글']], 'numeric')),
    ],
    onApply: d => {
      const r = editor.sortBlock(Number(d.querySelector('#sort-col').value), {
        descending: d.querySelector('#sort-order').value === 'desc', numeric: d.querySelector('#sort-kind').value === 'numeric' });
      if (r !== true) return r;
      return '';
    },
  });
}

// 줄/칸 개수 정하기
export function openGridDialog(editor) {
  const t = editor.propsTarget();
  if (!t) return null;
  return open(editor, {
    id: 'grid-dialog', title: '줄/칸 개수 정하기', okLabel: '정하기',
    rows: [row('줄 개수', number('grid-rows', t.table.rows, { min: 1, max: 100 })), row('칸 개수', number('grid-cols', t.table.cols, { min: 1, max: 40 }))],
    onApply: d => {
      const ok = editor.setTableGrid(Number(d.querySelector('#grid-rows').value), Number(d.querySelector('#grid-cols').value));
      return ok ? '' : '줄과 칸의 수가 그대로입니다.';
    },
  });
}

// 문자열을 표로 (toTable) and 표를 문자열로 (!toTable)
export function openConvertDialog(editor, toTable) {
  const sepOptions = [['tab', '탭'], ['comma', '쉼표'], ['space', '공백'], ['other', '그 밖의 글자']];
  return open(editor, {
    id: 'convert-dialog', title: toTable ? '문자열을 표로' : '표를 문자열로', okLabel: '바꾸기',
    rows: [
      row(toTable ? '칸을 나누는 글자' : '칸 사이에 넣을 글자', select('conv-sep', sepOptions, toTable ? 'tab' : 'tab'),
        h('input', { id: 'conv-other', type: 'text', maxlength: '1', class: 'num small', value: '|' })),
      h('p', { class: 'info', text: toTable ? '블록으로 지정한 문단마다 한 줄이 됩니다.' : '표의 줄마다 한 문단이 됩니다.' }),
    ],
    onApply: d => {
      const kind = d.querySelector('#conv-sep').value;
      const sep = kind === 'other' ? d.querySelector('#conv-other').value : kind;
      const r = toTable ? editor.textToTable(sep) : editor.tableToText(sep);
      return r === true ? '' : r;
    },
  });
}

export function installTableProps(Editor) {
  Object.assign(Editor.prototype, {
    openTableProps() { return openTableProps(this); },
    openSortDialog() { return openSortDialog(this); },
    openGridDialog() { return openGridDialog(this); },
    openConvertDialog(toTable) { return openConvertDialog(this, toTable); },
  });
}
