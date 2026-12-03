// The "확장" tabs of 글자 모양 and 문단 모양, and the editor methods behind tab definitions.
//
// Each `*ExtTab(cur, ...)` returns {rows, read(dialog, changes)}: the rows for dialogs.js, and a reader that adds the
// fields the user changed (compared with the shape `cur` the dialog started from) to `changes`.

import { h, select, number, row } from './dlgkit.js';
import { openTabDialog } from './tabdlg.js';

const LANG_LABELS = ['한글', '영문', '한자', '일어', '외국어', '기호', '사용자'];
export const LINE_SHAPES = [['SOLID', '실선'], ['DOT', '파선'], ['DASH', '점선'], ['DASH_DOT', '일점 쇄선'],
  ['DASH_DOT_DOT', '이점 쇄선'], ['LONG_DASH', '긴 파선'], ['CIRCLE', '원형 점선'], ['DOUBLE_SLIM', '이중선'],
  ['SLIM_THICK', '얇고 굵은 이중선'], ['THICK_SLIM', '굵고 얇은 이중선'], ['SLIM_THICK_SLIM', '삼중선'],
  ['WAVE', '물결선'], ['DOUBLE_WAVE', '이중 물결선']];
const OUTLINES = [['NONE', '없음'], ['SOLID', '실선'], ['DOT', '점선'], ['THICK', '굵은 실선'], ['DASH', '파선'],
  ['DASH_DOT', '일점 쇄선'], ['DASH_DOT_DOT', '이점 쇄선']];
const SHADOWS = [['NONE', '없음'], ['DROP', '비연속'], ['CONTINUOUS', '연속']];
const SYM_MARKS = [['NONE', '없음'], ['DOT_ABOVE', '검정 동그라미 ●'], ['RING_ABOVE', '속 빈 동그라미 ○'], ['CARON', 'ˇ'],
  ['TILDE', '˜'], ['SIDE', '･ (옆 점)'], ['COLON', ': (두 점)']];

const arr = (v, fallback) => (Array.isArray(v) && v.length === 7 ? v : Array(7).fill(fallback));
const sameArr = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);

// ------------------------------------------------------------ character --

export function charExtTab(cur) {
  const faces = arr(cur.faces, '');
  const ratio = arr(cur.ratio, 100);
  const spacing = arr(cur.spacing, 0);
  const rel = arr(cur.relSize, 100);
  const off = arr(cur.offset, 0);
  const cell = (id, value, opts) => h('td', {}, number(id, value, opts));
  const table = h('table', { class: 'langs' },
    h('thead', {}, h('tr', {}, ...['언어', '글꼴', '장평 %', '자간 %', '상대 크기 %', '글자 위치 %'].map(t => h('th', { text: t })))),
    h('tbody', {}, ...LANG_LABELS.map((label, k) => h('tr', {},
      h('th', { text: label }),
      h('td', {}, h('input', { id: `cx-face-${k}`, list: 'fmt-faces', value: faces[k] || '', spellcheck: false, autocomplete: 'off' })),
      cell(`cx-ratio-${k}`, ratio[k], { min: 50, max: 200 }),
      cell(`cx-spacing-${k}`, spacing[k], { min: -50, max: 50 }),
      cell(`cx-rel-${k}`, rel[k], { min: 10, max: 250 }),
      cell(`cx-off-${k}`, off[k], { min: -100, max: 100 })))));
  const relief = cur.emboss ? 'emboss' : cur.engrave ? 'engrave' : 'none';
  const rows = [
    h('div', { class: 'row wide' }, table),
    row('밑줄 모양', select('cx-ushape', LINE_SHAPES, cur.underlineShape || 'SOLID'),
      h('input', { id: 'cx-ucolor', type: 'color', value: (cur.underlineColor || '#000000').toLowerCase() })),
    row('취소선 모양', select('cx-sshape', LINE_SHAPES, cur.strikeShape || 'SOLID'),
      h('input', { id: 'cx-scolor', type: 'color', value: (cur.strikeColor || '#000000').toLowerCase() })),
    row('외곽선', select('cx-outline', OUTLINES, cur.outline || 'NONE')),
    row('그림자', select('cx-shadow', SHADOWS, cur.shadow || 'NONE'),
      h('input', { id: 'cx-shadow-color', type: 'color', value: (cur.shadowColor || '#b2b2b2').toLowerCase() })),
    row('그림자 간격 (%)', number('cx-shadow-x', cur.shadowX ?? 10, { min: -100, max: 100 }), number('cx-shadow-y', cur.shadowY ?? 10, { min: -100, max: 100 })),
    row('양각/음각', select('cx-relief', [['none', '없음'], ['emboss', '양각'], ['engrave', '음각']], relief)),
    row('강조점', select('cx-symmark', SYM_MARKS, cur.symMark || 'NONE')),
    row('옵션', h('span', { class: 'checks' },
      h('label', { class: 'inline' }, h('input', { id: 'cx-fontspace', type: 'checkbox', checked: !!cur.useFontSpace }), ' 글꼴에 어울리는 빈칸'),
      h('label', { class: 'inline' }, h('input', { id: 'cx-kerning', type: 'checkbox', checked: !!cur.useKerning }), ' 커닝'))),
  ];
  const read = (d, changes) => {
    const q = id => d.querySelector(`#${id}`);
    const per = (key, prefix, start, lo, hi, text = false) => {
      const next = (changes[key] ? [...changes[key]] : [...start]);
      for (let k = 0; k < 7; k++) {
        const raw = q(`${prefix}-${k}`).value;
        const v = text ? raw.trim() : Math.round(Number(raw));
        if (text ? !v : !(v >= lo && v <= hi)) continue;
        const was = text ? start[k] : start[k];
        if (v !== was) next[k] = v; // only what the user changed here; the basic tab fills all languages
      }
      if (!sameArr(next, start)) changes[key] = next;
    };
    per('faces', 'cx-face', faces, 0, 0, true);
    per('ratio', 'cx-ratio', ratio, 50, 200);
    per('spacing', 'cx-spacing', spacing, -50, 50);
    per('relSize', 'cx-rel', rel, 10, 250);
    per('offset', 'cx-off', off, -100, 100);
    const pick = (key, id, was) => { if (q(id).value !== was) changes[key] = q(id).value; };
    pick('underlineShape', 'cx-ushape', cur.underlineShape || 'SOLID');
    pick('strikeShape', 'cx-sshape', cur.strikeShape || 'SOLID');
    pick('outline', 'cx-outline', cur.outline || 'NONE');
    pick('shadow', 'cx-shadow', cur.shadow || 'NONE');
    pick('symMark', 'cx-symmark', cur.symMark || 'NONE');
    const col = (key, id, was) => { const v = q(id).value.toUpperCase(); if (v !== was.toUpperCase()) changes[key] = v; };
    col('underlineColor', 'cx-ucolor', cur.underlineColor || '#000000');
    col('strikeColor', 'cx-scolor', cur.strikeColor || '#000000');
    col('shadowColor', 'cx-shadow-color', cur.shadowColor || '#B2B2B2');
    for (const [key, id, was] of [['shadowX', 'cx-shadow-x', cur.shadowX ?? 10], ['shadowY', 'cx-shadow-y', cur.shadowY ?? 10]]) {
      const v = Math.round(Number(q(id).value));
      if (v >= -100 && v <= 100 && v !== was) changes[key] = v;
    }
    const rl = q('cx-relief').value;
    if (rl !== relief) Object.assign(changes, { emboss: rl === 'emboss', engrave: rl === 'engrave' });
    for (const [key, id, was] of [['useFontSpace', 'cx-fontspace', !!cur.useFontSpace], ['useKerning', 'cx-kerning', !!cur.useKerning]]) {
      if (q(id).checked !== was) changes[key] = q(id).checked;
    }
  };
  return { rows, read };
}

// ------------------------------------------------------------- paragraph --

const LATIN_BREAKS = [['KEEP_WORD', '단어'], ['HYPHENATION', '하이픈'], ['BREAK_WORD', '글자']];
const NON_LATIN_BREAKS = [['KEEP_WORD', '글자'], ['BREAK_WORD', '어절']];
const V_ALIGNS = [['BASELINE', '글꼴 기준'], ['TOP', '위'], ['CENTER', '가운데'], ['BOTTOM', '아래']];
const LINE_WRAPS = [['BREAK', '하지 않음'], ['SQUEEZE', '한 줄로 (글자 폭 줄임)'], ['KEEP', '한 줄로 (그대로)']];

const checkRow = (id, label, on) => h('label', { class: 'inline' }, h('input', { id, type: 'checkbox', checked: !!on }), ` ${label}`);

// `ctl`: {get(), set(id)} holds the tab definition id chosen with the 탭 설정 button (it starts as cur.tabDef).
export function paraExtTab(editor, cur, ctl) {
  const rows = [
    row('줄 나눔 (한글)', select('px-break-nonlatin', NON_LATIN_BREAKS, cur.breakNonLatin || 'KEEP_WORD')),
    row('줄 나눔 (영어)', select('px-break-latin', LATIN_BREAKS, cur.breakLatin || 'KEEP_WORD')),
    row('최소 공백 (%)', number('px-minspace', 100 - (cur.condense || 0), { min: 25, max: 100 })),
    row('쪽 나눔', h('span', { class: 'checks' },
      checkRow('px-widow', '과부/고아 줄 보호', cur.widowOrphan),
      checkRow('px-keepnext', '다음 문단과 함께', cur.keepWithNext),
      checkRow('px-keeplines', '문단 보호', cur.keepLines),
      checkRow('px-pagebreak', '문단 앞에서 항상 쪽 나눔', cur.pageBreakBefore))),
    row('한 줄로 입력', select('px-linewrap', LINE_WRAPS, cur.lineWrap || 'BREAK')),
    row('세로 정렬', select('px-valign', V_ALIGNS, cur.vAlign || 'BASELINE')),
    row('줄 격자', checkRow('px-grid', '편집 용지의 줄 격자 사용', cur.snapToGrid !== false)),
    row('탭', h('button', { type: 'button', id: 'px-tabs', text: '탭 설정…' }), h('span', { id: 'px-tabs-info', class: 'tabinfo' })),
  ];
  const wire = dlg => {
    const def = () => editor.doc.tabDefs?.[ctl.get()];
    const info = () => {
      const d = def();
      dlg.querySelector('#px-tabs-info').textContent = d && !d.gap
        ? `탭 ${d.tabs.length}개${d.autoLeft ? ' · 내어쓰기 자동 탭' : ''}${d.autoRight ? ' · 오른쪽 끝 자동 탭' : ''}` : '';
    };
    dlg.querySelector('#px-tabs').addEventListener('click', () => {
      openTabDialog(editor, { def: def(), onChanges: c => { ctl.set(c.tabDef); info(); } });
    });
    info();
  };
  const read = (d, changes) => {
    const q = id => d.querySelector(`#${id}`);
    const pick = (key, id, was) => { if (q(id).value !== was) changes[key] = q(id).value; };
    pick('breakNonLatin', 'px-break-nonlatin', cur.breakNonLatin || 'KEEP_WORD');
    pick('breakLatin', 'px-break-latin', cur.breakLatin || 'KEEP_WORD');
    pick('lineWrap', 'px-linewrap', cur.lineWrap || 'BREAK');
    pick('vAlign', 'px-valign', cur.vAlign || 'BASELINE');
    const min = Math.round(Number(q('px-minspace').value));
    if (!(min >= 25 && min <= 100)) throw new Error('최소 공백은 25%에서 100% 사이여야 합니다.');
    if (100 - min !== (cur.condense || 0)) changes.condense = 100 - min;
    if (ctl.get() !== cur.tabDef) changes.tabDef = ctl.get();
    for (const [key, id, was] of [['widowOrphan', 'px-widow', cur.widowOrphan], ['keepWithNext', 'px-keepnext', cur.keepWithNext],
      ['keepLines', 'px-keeplines', cur.keepLines], ['pageBreakBefore', 'px-pagebreak', cur.pageBreakBefore],
      ['snapToGrid', 'px-grid', cur.snapToGrid !== false]]) {
      if (q(id).checked !== !!was) changes[key] = q(id).checked;
    }
  };
  return { rows, read, wire };
}

// ---------------------------------------------------- editor: tab definitions --

export function installFormat2(Editor) {
  // The id of a tab definition equal to `def` ({autoLeft, autoRight, tabs}); the table only grows (see app/common.py).
  Editor.prototype.tabDefFor = function tabDefFor(def) {
    const table = (this.doc.tabDefs ||= []);
    const clean = {
      autoLeft: !!def.autoLeft, autoRight: !!def.autoRight,
      tabs: [...def.tabs].map(t => ({ pos: Math.round(t.pos), type: t.type, leader: t.leader || 'NONE' })).sort((a, b) => a.pos - b.pos),
    };
    const key = JSON.stringify(clean);
    const found = table.findIndex(d => !d.gap && JSON.stringify({ autoLeft: d.autoLeft, autoRight: d.autoRight, tabs: d.tabs }) === key);
    if (found >= 0) return found;
    table.push({ id: table.length, ...clean });
    return table.length - 1;
  };
  // Give the selected paragraphs the tab definition `def`.
  Editor.prototype.setTabs = function setTabs(def) {
    this.setPara({ tabDef: this.tabDefFor(def) });
  };
  // The tab definition the caret's paragraph uses.
  Editor.prototype.currentTabs = function currentTabs() {
    const ps = this.env.ps(this.para(this.sel.focus).ps);
    const d = this.doc.tabDefs?.[ps.tabDef];
    return d && !d.gap ? d : { autoLeft: false, autoRight: false, tabs: [] };
  };
}
