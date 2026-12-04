// 필드 (computed fields): 문서 필드 (날짜 %dte, 문서 날짜 %ddt, 파일 경로·이름 %pat, 문서 요약 %smr, 사용자 정보 %usr),
// 계산식 (%fmu, see formula.js and tableformula.js) and 상호 참조 (%xrf, see xref.js).
//
// A computed field is a fieldBegin {fieldType, command, name} and a fieldEnd with the text it shows between them (the
// same shape as a hyperlink, see marks.js). The shown text is what is saved: 한글 and this editor write it, and
// show it until the field is refreshed. The command says how the text is made:
//
//   fieldType   command                                   shows
//   SUMMERY     $title $subject $author $keywords         the 문서 정보 entry (model.meta)            [`$author` is 한글's,
//               $comments $lastsaveby                                                                  the rest is 추정]
//   USER_INFO   $user_name $user_company $user_dept ...   what is set in 사용자 정보 (this browser)        [추정]
//   DATE        a date pattern, e.g. `yyyy년 M월 d일 dddd`  the current date and time                    [추정]
//   DOC_DATE    `created:<pattern>` / `modified:<pattern>` 만든 / 마지막 저장 날짜                          [추정]
//               `<pattern>` alone: today's date, refreshed like DATE (new date fields use it: 한글 draws DATE empty [관찰])
//   PATH        $P$F (full path) $F (file) $P (folder)      where the file is                            [관찰: 한글 뷰어]
//   FORMULA     `=SUM(A1:A3);#,##0.00`                     the result, recomputed when a cell changes   [추정]
//   CROSSREF    `Crossref:set:…` (xref.js)                 page / number / text / 위·아래 of a bookmark    [추정]
//
// SUMMERY, FORMULA and CROSSREF are "live": the editor makes them again after every change of the document
// (settleFields), so they follow 문서 정보, the table cells and the layout. The others are made again when the file is
// opened and by 필드 새로 고침 (refreshComputedFields). A command this editor does not understand is left alone.

import * as M from './model.js';
import { h, row, open as openDialog } from './dlgkit.js';
import { evaluate, FormulaError, parseCommand, formatNumber, parseCellNumber, checkSyntax } from './formula.js';
import { computeXref, XREF_PREFIX } from './xref.js';

export const COMPUTED = ['SUMMERY', 'USER_INFO', 'DATE', 'DOC_DATE', 'PATH', 'FORMULA', 'CROSSREF'];
const LIVE = new Set(['SUMMERY', 'FORMULA', 'CROSSREF']);
export const isComputed = it => !('t' in it) && it.kind === 'fieldBegin' && COMPUTED.includes(it.fieldType);
export const FIELD_LABEL = {
  SUMMERY: '문서 요약', USER_INFO: '사용자 정보', DATE: '날짜', DOC_DATE: '문서 날짜', PATH: '파일 경로', FORMULA: '계산식', CROSSREF: '상호 참조',
};
export const BROKEN_COLOR = '#FF0000';

// -------------------------------------------------------------------- values --

export const SUMMARY_KEYS = [
  ['$title', '제목', 'title'], ['$subject', '주제', 'subject'], ['$author', '지은이', 'author'], ['$keywords', '키워드', 'keywords'],
  ['$comments', '기타(설명)', 'comments'], ['$lastsaveby', '마지막 저장한 사람', 'lastAuthor'],
];
export const USER_KEYS = [
  ['$user_name', '이름', 'name'], ['$user_company', '회사', 'company'], ['$user_dept', '부서', 'dept'], ['$user_position', '직위', 'position'],
  ['$user_phone', '전화', 'phone'], ['$user_fax', '팩스', 'fax'], ['$user_email', '전자 메일', 'email'], ['$user_address', '주소', 'address'],
];
// [관찰: 한글 뷰어] the command of a file name / path field: `$F` shows the file name, `$P` the folder (with the closing slash); an empty
// command, `$FileName` and `$FilePath` show the file name too, `$path $name $dir $filename $fullpath $docpath` show {?}. `$P$F` is the
// full path [관찰: 한글 뷰어]; `$F$P` shows only the name, `$P/$F` only the folder. The old keys `$path $name $dir` are still understood when a file with them is refreshed.
export const PATH_KEYS = [['$P$F', '파일 경로(전체)'], ['$F', '파일 이름'], ['$P', '폴더']];
export const DATE_PATTERNS = [
  'yyyy년 M월 d일 dddd', 'yyyy년 M월 d일', 'yyyy-MM-dd', 'yyyy. M. d.', 'yyyy. M. d. (ddd)', 'yyyy/MM/dd', 'yy. M. d.', 'M월 d일', 'dddd',
  'tt h:mm', 'tt h시 m분', 'HH:mm', 'HH:mm:ss', 'yyyy년 M월 d일 tt h:mm', 'yyyy-MM-dd HH:mm',
];

const WEEK = ['일', '월', '화', '수', '목', '금', '토'];
const pad = n => String(n).padStart(2, '0');

// `pattern` with yyyy yy MM M dddd ddd dd d tt hh h HH H mm m ss s replaced by the parts of `date`.
export function formatPattern(pattern, date = new Date()) {
  const h12 = date.getHours() % 12 || 12;
  const parts = {
    yyyy: String(date.getFullYear()), yy: pad(date.getFullYear() % 100), MM: pad(date.getMonth() + 1), M: String(date.getMonth() + 1),
    dddd: `${WEEK[date.getDay()]}요일`, ddd: WEEK[date.getDay()], dd: pad(date.getDate()), d: String(date.getDate()),
    tt: date.getHours() < 12 ? '오전' : '오후', hh: pad(h12), h: String(h12), HH: pad(date.getHours()), H: String(date.getHours()),
    mm: pad(date.getMinutes()), m: String(date.getMinutes()), ss: pad(date.getSeconds()), s: String(date.getSeconds()),
  };
  return pattern.replace(/yyyy|yy|MM|M|dddd|ddd|dd|d|tt|hh|h|HH|H|mm|m|ss|s/g, t => parts[t]);
}

export function docDateCommand(which, pattern) { return `${which}:${pattern}`; }
export function parseDocDate(command) {
  const m = /^(created|modified):([\s\S]*)$/.exec(command);
  return m ? { which: m[1], pattern: m[2] } : { which: 'created', pattern: command };
}

const USER_STORE = 'opendocs-userinfo';
export function userInfo() {
  try { return JSON.parse(localStorage.getItem(USER_STORE) || '{}') || {}; } catch (err) { return {}; }
}
export function saveUserInfo(info) {
  try { localStorage.setItem(USER_STORE, JSON.stringify(info)); } catch (err) { /* storage may be unavailable */ }
}

const pathOf = editor => editor.filePath || '';
const nameOf = editor => editor.fileName || '';

function simpleValue(editor, type, command, now) {
  const meta = editor.doc.meta || {};
  if (type === 'SUMMERY') {
    const k = SUMMARY_KEYS.find(x => x[0] === command);
    return k ? String(meta[k[2]] ?? '').replace(/[\r\n]+/g, ' ') : null;
  }
  if (type === 'USER_INFO') {
    const k = USER_KEYS.find(x => x[0] === command);
    return k ? String(userInfo()[k[2]] ?? '') : null;
  }
  if (type === 'DATE') return formatPattern(command, now);
  if (type === 'DOC_DATE') {
    if (!/^(created|modified):/.test(command)) return formatPattern(command, now); // today's date (a new "날짜" field is made this way)
    const { which, pattern } = parseDocDate(command);
    const iso = which === 'modified' ? meta.modified || meta.created : meta.created;
    const d = iso ? new Date(iso) : now;
    return formatPattern(pattern, Number.isNaN(d.getTime()) ? now : d);
  }
  if (type === 'PATH') {
    const path = pathOf(editor);
    const dir = path ? path.replace(/[^\\/]*$/, '') : '';
    if (command === '$P$F' || command === '$path') return path || nameOf(editor);
    if (command === '$F' || command === '$name') return nameOf(editor);
    if (command === '$P') return dir;
    if (command === '$dir') return dir.replace(/[\\/]$/, '');
    return null;
  }
  return null;
}

// ----------------------------------------------------------------- settling --

const NONE = [];
const scanCache = new WeakMap();

// The computed fields of paragraph `p` that begin and end in it: [{bi, ei, from, to, begin}].
export function computedSpans(p) {
  let out = scanCache.get(p);
  if (out === undefined) {
    out = NONE;
    if (p.items.some(isComputed)) out = M.fieldSpans(p).filter(s => isComputed(s.begin)).sort((a, b) => a.bi - b.bi);
    scanCache.set(p, out);
  }
  return out;
}

const innerText = (p, s) => p.items.slice(s.bi + 1, s.ei).map(it => ('t' in it ? it.t : '')).join('');
const innerPlain = (p, s) => p.items.slice(s.bi + 1, s.ei).every(it => 't' in it);

// Does the document have a computed field at all? (cheap: one cached look at every paragraph)
export function hasComputed(doc) {
  for (const info of M.indexOf(doc).lists.values()) for (const p of info.paragraphs) if (computedSpans(p).length) return true;
  return false;
}

// Where a FORMULA field sits in a table: {table, cell, row, col, ...}, or null.
function cellContext(doc, info) {
  const par = info.parent;
  if (!par) return null;
  const table = M.paragraphsOf(doc, par.list)[par.para].items[par.item];
  if (!table || table.kind !== 'table') return null;
  const cell = table.lists[par.k];
  return cell && !cell.caption ? { table, cell } : null;
}

const gridCache = new WeakMap();
function gridOf(table) {
  let g = gridCache.get(table);
  if (!g) {
    const owner = Array.from({ length: table.rows }, () => new Array(table.cols).fill(null));
    for (const c of table.lists) {
      if (c.caption) continue;
      for (let r = c.row; r < Math.min(c.row + c.rowSpan, table.rows); r++) {
        for (let q = c.col; q < Math.min(c.col + c.colSpan, table.cols); q++) owner[r][q] = c;
      }
    }
    g = { owner };
    gridCache.set(table, g);
  }
  return g;
}

const cellPlain = c => c.paragraphs.map(p => p.items.map(it => ('t' in it ? it.t : '')).join('')).join('\n');

// The number a formula cell shows, with a memo shared by one pass over the document.
function tableCalc(ctx, table) {
  let calc = ctx.tables.get(table);
  if (calc) return calc;
  const g = gridOf(table);
  const memo = new Map();
  const IN_PROGRESS = Symbol('in progress');
  const formulaOf = cell => {
    for (const p of cell.paragraphs) {
      const s = computedSpans(p).find(x => x.begin.fieldType === 'FORMULA');
      if (s && !checkSyntax(parseCommand(s.begin.command).formula)) return s.begin.command;
    }
    return null;
  };
  const envFor = cell => ({
    rows: table.rows, cols: table.cols, row: cell.row, col: cell.col, rowSpan: cell.rowSpan, colSpan: cell.colSpan,
    key: (r, c) => g.owner[r]?.[c] ?? `${r},${c}`,
    number: (r, c) => {
      const owner = g.owner[r]?.[c];
      return owner ? valueOf(owner) : null;
    },
  });
  const valueOf = cell => {
    if (memo.has(cell)) {
      const v = memo.get(cell);
      if (v === IN_PROGRESS) throw new FormulaError('순환 참조');
      if (v instanceof FormulaError) throw v;
      return v;
    }
    const command = formulaOf(cell);
    if (command === null) {
      const n = parseCellNumber(cellPlain(cell));
      memo.set(cell, n);
      return n;
    }
    memo.set(cell, IN_PROGRESS);
    try {
      const v = evaluate(parseCommand(command).formula, envFor(cell));
      memo.set(cell, v);
      return v;
    } catch (err) {
      if (err instanceof FormulaError) { memo.set(cell, err); throw err; }
      throw err;
    }
  };
  calc = { valueOf, memo, envFor, IN_PROGRESS };
  ctx.tables.set(table, calc);
  return calc;
}

// The cell of the table the caret is in: {table, cell, list, para} or null.
export function caretCell(editor) {
  const pos = editor.sel.focus;
  const info = M.indexOf(editor.doc).lists.get(pos.list);
  const cc = info ? cellContext(editor.doc, info) : null;
  return cc ? { ...cc, list: pos.list } : null;
}

// What the formula `command` would show in `cell` of `table` (the cell counts as being computed, so a formula that
// reads its own cell is a circular reference): {text, error}.
export function previewFormula(editor, table, cell, command) {
  const { formula, format } = parseCommand(command);
  const bad = checkSyntax(formula);
  if (bad) return { text: bad, error: true };
  const calc = tableCalc({ tables: new Map(), doc: editor.doc }, table);
  calc.memo.set(cell, calc.IN_PROGRESS);
  try {
    return { text: formatNumber(evaluate(formula, calc.envFor(cell)), format), error: false };
  } catch (err) {
    if (err instanceof FormulaError) return { text: `#${err.message.replace(/[.。]$/, '')}`, error: true };
    throw err;
  }
}

function computeFormula(ctx, t) {
  const cc = cellContext(ctx.doc, t.info);
  const { formula, format } = parseCommand(t.span.begin.command);
  if (checkSyntax(formula)) return null; // not a formula this editor reads: leave the text
  if (!cc) return { text: '#표 밖', broken: true };
  try {
    const v = tableCalc(ctx, cc.table).valueOf(cc.cell);
    if (v === null) return null;
    const explicit = /;/.test(t.span.begin.command);
    return { text: formatNumber(v, format), value: v, explicit };
  } catch (err) {
    if (err instanceof FormulaError) return { text: `#${err.message.replace(/[.。]$/, '')}`, broken: true };
    throw err;
  }
}

// A FORMULA or CROSSREF field written in the form this editor writes (a command a file from 한글 has may mean something
// else, so such a field is only made again after an edit, and only when its value really changed).
const writtenHere = begin => {
  if (begin.fieldType === 'CROSSREF') return String(begin.command).startsWith(XREF_PREFIX);
  if (begin.fieldType === 'FORMULA') return /;/.test(begin.command);
  return true;
};

const near = (a, b) => Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a), Math.abs(b));

function computeOne(ctx, t) {
  const type = t.span.begin.fieldType;
  const command = t.span.begin.command || '';
  if (type === 'FORMULA') return computeFormula(ctx, t);
  if (type === 'CROSSREF') return computeXref(ctx, t);
  if (!LIVE.has(type) && !ctx.all) return null;
  const text = simpleValue(ctx.editor, type, command, ctx.now);
  return text === null ? null : { text };
}

// Make the shown text of the computed fields of `editor.doc` again; the document is replaced (no undo step of its own)
// when something changed. `initial`: the document was just opened. `all`: the fields that only change on request too.
// Returns the number of fields changed.
export function settleFields(editor, { initial = false, all = false } = {}) {
  const doc = editor.doc;
  const found = [];
  for (const [list, info] of M.indexOf(doc).lists) {
    info.paragraphs.forEach((p, para) => {
      for (const span of computedSpans(p)) found.push({ list, para, p, span, info });
    });
  }
  if (!found.length) return 0;
  const ctx = { editor, doc, env: editor.env, layout: editor.layout, now: new Date(), all: all || initial, tables: new Map(), initial };
  const edits = new Map();
  for (const t of found) {
    if (!innerPlain(t.p, t.span)) continue;
    if (initial && !writtenHere(t.span.begin)) continue;
    const r = computeOne(ctx, t);
    if (!r) continue;
    const cur = innerText(t.p, t.span);
    const inner = t.p.items.slice(t.span.bi + 1, t.span.ei).find(it => 't' in it);
    const red = !!inner && editor.env.cs(inner.cs).color === BROKEN_COLOR;
    if (r.value !== undefined && !r.explicit && !r.broken) {
      const old = parseCellNumber(cur);
      if (old !== null && near(old, r.value)) continue; // a value 한글 wrote in its own format
    }
    if (cur === r.text && (!r.broken || red)) continue;
    const base = inner && !red ? inner.cs : t.span.begin.cs;
    const cs = r.broken ? editor.derive(doc.charShapes, base, { color: BROKEN_COLOR }) : base;
    const key = `${t.list}#${t.para}`;
    if (!edits.has(key)) edits.set(key, { list: t.list, para: t.para, items: [] });
    edits.get(key).items.push({ span: t.span, text: r.text, cs });
  }
  if (!edits.size) return 0;
  const byList = new Map();
  for (const e of edits.values()) {
    if (!byList.has(e.list)) byList.set(e.list, []);
    byList.get(e.list).push(e);
  }
  let next = doc;
  const moves = [];
  let count = 0;
  for (const [list, group] of byList) {
    const paras = M.paragraphsOf(next, list).slice();
    for (const e of group) {
      let p = paras[e.para];
      // from the last field of the paragraph to the first: the offsets of the earlier ones stay valid
      for (const f of e.items.sort((a, b) => b.span.from - a.span.from)) {
        p = M.replaceInPara(p, f.span.from, f.span.to, f.text ? [{ t: f.text, cs: f.cs }] : []);
        moves.push({ list, para: e.para, from: f.span.from, to: f.span.to, len: f.text.length });
        count += 1;
      }
      paras[e.para] = p;
    }
    next = M.withList(next, list, paras);
  }
  moves.sort((a, b) => a.from - b.from);
  const fix = pos => {
    let delta = 0;
    let off = null;
    for (const m of moves) {
      if (m.list !== pos.list || m.para !== pos.para || pos.off <= m.from) continue;
      if (pos.off >= m.to) delta += m.len - (m.to - m.from);
      else off = m.from + delta + m.len; // inside the text that was made again: after it
    }
    const next = off === null ? pos.off + delta : off;
    return next === pos.off ? pos : { ...pos, off: next };
  };
  editor.sel = { anchor: fix(editor.sel.anchor), focus: fix(editor.sel.focus) };
  if (editor.lastEdit && editor.lastEdit.doc === doc) editor.lastEdit.doc = next;
  editor.doc = next;
  if (initial) editor.saved = next; // opening a file does not make it "changed"
  return count;
}

// -------------------------------------------------------------------- editor --

const methods = {
  // The innermost computed field (of `types`) around the caret: {bi, ei, from, to, begin, list, para}.
  computedFieldAt(types = COMPUTED, pos = this.sel.focus) {
    const p = M.indexOf(this.doc).lists.get(pos.list)?.paragraphs[pos.para];
    if (!p) return null;
    const spans = computedSpans(p).filter(s => types.includes(s.begin.fieldType) && s.from <= pos.off && pos.off <= s.to);
    spans.sort((a, b) => (a.to - a.from) - (b.to - b.from));
    return spans[0] ? { ...spans[0], list: pos.list, para: pos.para } : null;
  },

  // A new computed field at the caret showing `text` (the selection is replaced). Returns an error message or null.
  insertComputedField({ fieldType, command, text, name = '' }) {
    // [관찰: 한글 뷰어] a DATE field is drawn empty whatever its command, a DOC_DATE field shows its stored text: a new date field is
    // a DOC_DATE one with the date as its text and the pattern as its command (no created:/modified: prefix: it still shows today's date when refreshed)
    if (fieldType === 'DATE') fieldType = 'DOC_DATE';
    if (!COMPUTED.includes(fieldType)) return '만들 수 없는 필드입니다.';
    if (!command || command.length > 2000) return '필드 내용이 올바르지 않습니다.';
    if (/[\u0000-\u001f]/.test(text || '')) return '필드에 제어 문자를 쓸 수 없습니다.';
    const { doc, pos } = this.withoutSelection();
    const cs = this.typingShape(doc, pos);
    const tb = M.newTmp();
    const te = M.newTmp();
    const items = [{ tmp: tb, c: `~${tb}`, cs, kind: 'fieldBegin', fieldType, command, name }];
    if (text) items.push({ t: text, cs });
    items.push({ tmp: te, c: `~${te}`, cs, kind: 'fieldEnd', begin: tb });
    const r = M.insertChunks(doc, pos, [items]);
    this.commit(r.doc, { anchor: r.pos, focus: r.pos });
    return null;
  },

  // Change the command of the computed field `c`; the text follows when the editor makes the field again.
  setFieldCommand(c, command) {
    const loc = M.indexOf(this.doc).ctrls.get(c);
    if (!loc) return '필드를 찾을 수 없습니다.';
    const p = M.paragraphsOf(this.doc, loc.list)[loc.para];
    const items = p.items.slice();
    items[loc.item] = { ...items[loc.item], command };
    this.commit(M.withPara(this.doc, loc.list, loc.para, { ...p, items }), this.sel);
    return null;
  },

  // 필드 새로 고침: every computed field is made again (one undo step). Returns how many fields changed.
  refreshComputedFields() {
    const before = this.doc;
    const sel = this.sel;
    const n = settleFields(this, { all: true });
    if (!n) return 0;
    const after = this.doc;
    const after_sel = this.sel;
    this.doc = before;
    this.sel = sel;
    this.commit(after, after_sel);
    return n;
  },

  // Leave the text of the computed field around the caret and drop the field marks (the text is then ordinary text).
  unlinkComputedField() {
    const f = this.computedFieldAt();
    if (!f) return false;
    const p = M.paragraphsOf(this.doc, f.list)[f.para];
    const items = p.items.filter((_, i) => i !== f.bi && i !== f.ei);
    const fix = pos => (pos.list === f.list && pos.para === f.para ? { ...pos, off: pos.off - (pos.off > f.from - 1 ? 1 : 0) - (pos.off > f.to ? 1 : 0) } : pos);
    const sel = { anchor: fix(this.sel.anchor), focus: fix(this.sel.focus) };
    this.commit(M.withPara(this.doc, f.list, f.para, { ...p, items: M.mergeItems(items) }), sel);
    return true;
  },

  // The computed field of `types` under a point of the page area, or null (like linkAtPoint).
  computedAtPoint(clientX, clientY, types = COMPUTED) {
    const pos = this.hit(clientX, clientY);
    if (!pos) return null;
    const p = M.indexOf(this.doc).lists.get(pos.list)?.paragraphs[pos.para];
    if (!p) return null;
    const spans = computedSpans(p).filter(s => types.includes(s.begin.fieldType) && s.to > s.from);
    if (!spans.length) return null;
    const pageEl = document.elementFromPoint(clientX, clientY)?.closest?.('.page');
    if (!pageEl) return null;
    const box = pageEl.getBoundingClientRect();
    const k = this.scale();
    const x = (clientX - box.left) / k;
    const y = (clientY - box.top) / k;
    const pageIndex = Number(pageEl.dataset.i);
    for (const s of spans) {
      const rects = this.selectionRects({ anchor: { list: pos.list, para: pos.para, off: s.from }, focus: { list: pos.list, para: pos.para, off: s.to } });
      if (rects.some(r => r.pageIndex === pageIndex && x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h)) return { ...s, list: pos.list, para: pos.para };
    }
    return null;
  },
};

export function installDocFields(Editor) {
  Object.assign(Editor.prototype, methods);
  const baseUpdate = Editor.prototype.update;
  Editor.prototype.update = function update(opts) {
    baseUpdate.call(this, opts);
    if (this.settlingFields) return;
    this.settlingFields = true;
    try {
      for (let i = 0; i < 3; i++) {
        if (!settleFields(this, { initial: !!this.openingDoc && i === 0 })) break;
        baseUpdate.call(this, { ...(opts || {}), scroll: false });
      }
    } finally {
      this.settlingFields = false;
    }
  };
  const baseLoad = Editor.prototype.load;
  Editor.prototype.load = function load(model) {
    this.openingDoc = true;
    try { return baseLoad.call(this, model); } finally { this.openingDoc = false; }
  };
}

// ------------------------------------------------------------------------ UI --

export function setupDocFieldsUi({ editor, toast }) {
  const say = r => { if (r) toast(r, 'error'); };
  const now = () => new Date();

  // 입력 > 필드 입력: 문서 요약 / 사용자 정보 / 현재 날짜·시간 / 파일 이름·경로 / 만든 날짜
  const fieldDialog = () => {
    const current = editor.computedFieldAt(['SUMMERY', 'USER_INFO', 'DATE', 'DOC_DATE', 'PATH']);
    const choices = {};
    const lists = {};
    const tabKinds = [
      ['SUMMERY', '문서 요약', SUMMARY_KEYS.map(([cmd, label]) => [cmd, label])],
      ['USER_INFO', '사용자 정보', USER_KEYS.map(([cmd, label]) => [cmd, label])],
      ['DATE', '현재 날짜/시간', DATE_PATTERNS.map(p => [p, p])],
      ['PATH', '파일 이름/경로', PATH_KEYS],
      ['DOC_DATE', '만든 날짜', [...DATE_PATTERNS.map(p => [docDateCommand('created', p), p]),
        ...['yyyy-MM-dd HH:mm'].map(p => [docDateCommand('modified', p), `마지막 저장: ${p}`])]],
    ];
    const preview = (type, command) => {
      const v = simpleValue(editor, type, command, now());
      return v === null ? '' : v;
    };
    const infoFields = {};
    const tabs = tabKinds.map(([type, label, options]) => {
      const list = h('select', { id: `fld-${type}`, size: String(Math.min(options.length, 9)), class: 'dt-list' });
      options.forEach(([cmd, text], i) => {
        const opt = h('option', { value: String(i), text: type === 'DATE' || type === 'DOC_DATE' ? `${preview(type, cmd) || '(없음)'}   ${text}` : `${text}: ${preview(type, cmd) || '(없음)'}` });
        list.append(opt);
      });
      const at = current && current.begin.fieldType === type ? options.findIndex(o => o[0] === current.begin.command) : -1;
      list.value = String(Math.max(at, 0));
      lists[type] = { list, options };
      const rows = [h('div', { class: 'row list' }, h('span', { class: 'lbl', text: '항목' }), list)];
      if (type === 'USER_INFO') {
        const info = userInfo();
        for (const [, ulabel, key] of USER_KEYS) {
          const input = h('input', { id: `fld-user-${key}`, type: 'text', value: info[key] || '', spellcheck: 'false' });
          infoFields[key] = input;
          rows.push(row(`${ulabel} 값`, input));
        }
        rows.push(h('div', { class: 'info', text: '사용자 정보는 이 브라우저에만 저장됩니다.' }));
      }
      if (type === 'PATH') rows.push(h('div', { class: 'info', id: 'fld-path-info', text: editor.filePath ? '' : '저장하지 않은 문서는 경로가 없어 파일 이름만 보입니다.' }));
      return [label, rows];
    });
    const dlg = openDialog(editor, {
      id: 'field-dialog', title: current ? '필드 고치기' : '필드 입력', okLabel: current ? '고치기' : '넣기', tabs,
      onApply: d => {
        const active = tabKinds.find((_, k) => d.querySelector(`#field-dialog-tab${k}`)?.getAttribute('aria-selected') === 'true');
        const type = active[0];
        const { list, options } = lists[type];
        const command = options[Number(list.value)]?.[0];
        if (!command) return '항목을 고르세요.';
        if (type === 'USER_INFO') {
          const info = Object.fromEntries(Object.entries(infoFields).map(([k, el]) => [k, el.value]));
          saveUserInfo(info);
        }
        const text = simpleValue(editor, type, command, now()) ?? '';
        if (current && current.begin.fieldType === type) {
          const msg = editor.setFieldCommand(current.begin.c, command);
          if (!msg) editor.refreshComputedFields();
          return msg;
        }
        if (current) return '같은 종류의 필드로만 고칠 수 있습니다. 필드 밖에서 새로 넣으세요.';
        return editor.insertComputedField({ fieldType: type, command, text });
      },
    });
    const first = current ? tabKinds.findIndex(k => k[0] === current.begin.fieldType) : 0;
    if (first > 0) dlg.querySelector(`#field-dialog-tab${first}`)?.click();
  };

  const refresh = () => {
    const n = editor.refreshComputedFields();
    toast(n ? `필드 ${n}개를 새로 고쳤습니다.` : '바뀐 필드가 없습니다.');
    editor.focus();
  };

  // Ctrl/⌘+click on a cross reference goes to its target (xref.js sets editor.xrefUi)
  editor.fieldsUi = { field: fieldDialog, refresh, say };
  return editor.fieldsUi;
}
