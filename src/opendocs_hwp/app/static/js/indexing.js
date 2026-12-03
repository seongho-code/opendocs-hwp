// 찾아보기 (index): 찾아보기 표시 (index marks) and 찾아보기 만들기 (an index made of ordinary paragraphs).
//
// An index mark is a control {kind: 'indexMark', first, second} (HWP 5.0 `idxm`, HWPX hp:indexmark with firstKey and
// secondKey) that takes no room in the text. 찾아보기 만들기 collects the marks of the body text and writes, at the
// caret, the same kind of block the 차례 is (toc.js): paragraphs with a right tab and a leader, the page numbers of
// every mark next to its key. Keys are sorted and grouped by the first letter (한글: 초성 ㄱ ㄴ ㄷ …; 영문: A B C …;
// 숫자, 기호). [추정]: the public format description has no index control, so the block is not a 한글 찾아보기 field.
//
//   * a first key line "<key>⇥<pages>", second keys below it, indented by spaces;
//   * a group heading line (ㄱ, A, …) when 글자 묶음 is on;
//   * the first paragraph holds the marker bookmark `_IdxBlock<n>_<flags>` (flags: t title, s second keys, p page
//     numbers, g group headings, r page ranges "3–5", d dot leader) and the last paragraph holds `_IdxEnd<n>`, so
//     찾아보기 새로 고침 finds the block again and makes it with the same options.
// Page numbers come from the editor's layout and are made again until they are stable (the index moves what follows it).

import * as M from './model.js';
import { caretRect } from './layout.js';
import { plainText } from './outline.js';
import { h, row, open as openDialog } from './dlgkit.js';
import { ensureTab, bodyWidth, viewOf, nextNumber, newBookmark } from './toc.js';

const BLOCK = /^_IdxBlock(\d+)_([tspgrd]*)$/;
const END = /^_IdxEnd(\d+)$/;
const KEY_MAX = 255;
const hasControl = s => [...s].some(c => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127);

export function checkKey(value, { required }) {
  if (value.length > KEY_MAX) return `찾을 말은 ${KEY_MAX}자까지입니다.`;
  if (hasControl(value)) return '제어 문자를 쓸 수 없습니다.';
  if (value !== value.trim()) return '앞뒤에 빈칸을 둘 수 없습니다.';
  if (required && !value) return '첫째 키를 쓰세요.';
  return null;
}

// ---------------------------------------------------------------- sorting --

const CHO = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ';
const BASE = { ㄲ: 'ㄱ', ㄸ: 'ㄷ', ㅃ: 'ㅂ', ㅆ: 'ㅅ', ㅉ: 'ㅈ' };
const HANGUL_ORDER = 'ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ';

// {rank, label} of the group a key belongs to: 기호, 숫자, 한글 초성, 영문, 한자·그 밖.
export function groupOf(key) {
  const ch = [...String(key).trim()][0] || '';
  const code = ch.codePointAt(0) || 0;
  if (code >= 0xac00 && code <= 0xd7a3) {
    const cho = CHO[Math.floor((code - 0xac00) / 588)];
    const base = BASE[cho] || cho;
    return { rank: 2 + HANGUL_ORDER.indexOf(base) / 100, label: base };
  }
  if (code >= 0x3131 && code <= 0x314e) {
    const base = BASE[ch] || ch;
    const at = HANGUL_ORDER.indexOf(base);
    if (at >= 0) return { rank: 2 + at / 100, label: base };
  }
  const plain = ch.normalize('NFD')[0] || '';
  if (/[A-Za-z]/.test(plain)) return { rank: 3 + (plain.toUpperCase().charCodeAt(0) - 65) / 100, label: plain.toUpperCase() };
  if (/[0-9]/.test(ch)) return { rank: 1, label: '숫자' };
  if (/[一-鿿㐀-䶿]/.test(ch)) return { rank: 4, label: '한자' };
  if (!ch || /[\p{P}\p{S}\s]/u.test(ch)) return { rank: 0, label: '기호' };
  return { rank: 5, label: '기타' };
}

const byKey = (a, b) => {
  const ga = groupOf(a);
  const gb = groupOf(b);
  return ga.rank - gb.rank || a.localeCompare(b, 'ko');
};

// "3, 5–7, 9": ascending page numbers (numbers as printed are strings when they are not plain numbers)
export function pageList(pages, ranges) {
  const sorted = [...new Set(pages)].sort((a, b) => a - b);
  if (!ranges) return sorted.join(', ');
  const out = [];
  for (let i = 0; i < sorted.length;) {
    let j = i;
    while (j + 1 < sorted.length && sorted[j + 1] === sorted[j] + 1) j++;
    if (j - i >= 2) out.push(`${sorted[i]}–${sorted[j]}`);
    else for (let k = i; k <= j; k++) out.push(String(sorted[k]));
    i = j + 1;
  }
  return out.join(', ');
}

// The sorted index: [{label, entries: [{key, pages: [..], seconds: [{key, pages}]}]}] from [{first, second, page}].
export function buildIndex(marks, { seconds = true } = {}) {
  const firsts = new Map();
  for (const m of marks) {
    if (!firsts.has(m.first)) firsts.set(m.first, { key: m.first, pages: [], seconds: new Map() });
    const f = firsts.get(m.first);
    if (m.second && seconds) {
      if (!f.seconds.has(m.second)) f.seconds.set(m.second, { key: m.second, pages: [] });
      f.seconds.get(m.second).pages.push(m.page);
    } else {
      f.pages.push(m.page);
    }
  }
  const groups = new Map();
  for (const f of [...firsts.values()].sort((a, b) => byKey(a.key, b.key))) {
    const g = groupOf(f.key);
    if (!groups.has(g.label)) groups.set(g.label, { label: g.label, rank: g.rank, entries: [] });
    groups.get(g.label).entries.push({ ...f, seconds: [...f.seconds.values()].sort((a, b) => a.key.localeCompare(b.key, 'ko')) });
  }
  return [...groups.values()].sort((a, b) => a.rank - b.rank);
}

// ---------------------------------------------------------------- the marks --

// Every index mark of the document: [{c, first, second, pos, item}] in document order.
export function indexMarksOf(doc) {
  const out = [];
  for (const [list, info] of M.indexOf(doc).lists) {
    info.paragraphs.forEach((p, para) => {
      let off = 0;
      for (const it of p.items) {
        if (!('t' in it) && it.kind === 'indexMark') out.push({ c: it.c, first: it.first || '', second: it.second || '', pos: { list, para, off }, item: it, zone: info.zone });
        off += M.itemLen(it);
      }
    });
  }
  return out;
}

const methods = {
  // The index mark right before or after the caret (they take no room, so the caret is next to them), or null.
  indexMarkNear(pos = this.sel.focus) { return this.markNear('indexMark', pos); },

  // An index mark with `first` (and `second`) at the caret. Returns an error message or null.
  insertIndexMark({ first, second = '' }) {
    const bad = checkKey(first, { required: true }) || checkKey(second, { required: false });
    if (bad) return bad;
    const pos = M.collapsed(this.sel) ? this.strip(this.sel.focus) : this.strip(M.orderedSel(this.sel)[0]);
    const tmp = M.newTmp();
    const item = { tmp, c: `~${tmp}`, cs: M.shapeAt(M.paraAt(this.doc, pos), pos.off), kind: 'indexMark', first, second };
    const r = M.insertChunks(this.doc, pos, [[item]]);
    const shift = p => (p.list === pos.list && p.para === pos.para && p.off > pos.off ? { ...p, off: p.off + 1 } : p);
    const sel = M.collapsed(this.sel) ? { anchor: r.pos, focus: r.pos } : { anchor: shift(this.sel.anchor), focus: shift(this.sel.focus) };
    this.commit(r.doc, sel);
    return null;
  },

  editIndexMark(c, { first, second = '' }) {
    const bad = checkKey(first, { required: true }) || checkKey(second, { required: false });
    if (bad) return bad;
    const loc = M.indexOf(this.doc).ctrls.get(c);
    if (!loc) return '찾아보기 표시를 찾을 수 없습니다.';
    const p = M.paragraphsOf(this.doc, loc.list)[loc.para];
    const items = p.items.slice();
    items[loc.item] = { ...items[loc.item], first, second };
    this.commit(M.withPara(this.doc, loc.list, loc.para, { ...p, items }), this.sel);
    return null;
  },

  removeIndexMark(c) {
    const loc = M.indexOf(this.doc).ctrls.get(c);
    if (!loc) return false;
    const p = M.paragraphsOf(this.doc, loc.list)[loc.para];
    const off = M.offsetOfItem(p, loc.item);
    const items = p.items.filter((_, i) => i !== loc.item);
    const fix = pos => (pos.list === loc.list && pos.para === loc.para && pos.off > off ? { ...pos, off: pos.off - 1 } : pos);
    this.commit(M.withPara(this.doc, loc.list, loc.para, { ...p, items: M.mergeItems(items) }), { anchor: fix(this.sel.anchor), focus: fix(this.sel.focus) });
    return true;
  },

  indexContext() {
    const near = this.indexMarkNear();
    const ui = this.indexUi;
    if (!near || !ui) return [];
    return [
      { id: 'idxm-edit', label: '찾아보기 표시 고치기…', run: () => ui.mark() },
      { id: 'idxm-del', label: '찾아보기 표시 지우기', run: () => this.removeIndexMark(near.item.c) },
    ];
  },
};

export function installIndexing(Editor) {
  Object.assign(Editor.prototype, methods);
  const context = Editor.prototype.marksContext;
  Editor.prototype.marksContext = function marksContext() {
    return [...context.call(this), ...this.indexContext()];
  };
}

// ------------------------------------------------------------------- blocks --

const optionFlags = o => `${o.title ? 't' : ''}${o.seconds ? 's' : ''}${o.pageNumbers ? 'p' : ''}${o.groups ? 'g' : ''}${o.ranges ? 'r' : ''}${o.leader !== 'NONE' ? 'd' : ''}`;
const parseFlags = f => ({ title: f.includes('t'), seconds: f.includes('s'), pageNumbers: f.includes('p'), groups: f.includes('g'), ranges: f.includes('r'), leader: f.includes('d') ? 'DASH' : 'NONE' });

// The blocks of the document: [{list, start, end (exclusive), n, flags: options, ps}].
export function findIndexBlocks(doc) {
  const blocks = [];
  doc.sections.forEach((sec, si) => {
    const list = `s${si}`;
    const paras = sec.paragraphs;
    for (let i = 0; i < paras.length; i++) {
      const mk = paras[i].items.find(it => !('t' in it) && it.kind === 'bookmark' && BLOCK.test(it.name || ''));
      if (!mk) continue;
      const [, n, flags] = BLOCK.exec(mk.name);
      let end = -1;
      for (let j = i; j < paras.length; j++) {
        if (paras[j].items.some(it => !('t' in it) && it.kind === 'bookmark' && END.exec(it.name || '')?.[1] === n)) { end = j + 1; break; }
        if (j > i && paras[j].items.some(it => !('t' in it) && it.kind === 'bookmark' && BLOCK.test(it.name || ''))) break;
      }
      if (end < 0) continue; // the end mark is gone: not a block we can make again
      blocks.push({ list, si, start: i, end, n, options: parseFlags(flags), ps: paras[i].ps, title: paras[i].items.length ? plainText(paras[i]) : '' });
      i = end - 1;
    }
  });
  return blocks;
}

// The index marks of the body (not in headers, footnotes or the block itself) with the page of each, in `view`.
function marksWithPages(view, skip) {
  const out = [];
  for (const m of indexMarksOf(view.doc)) {
    if (m.zone !== 'body' || !m.first || skip(m.pos)) continue;
    const r = caretRect(view.layout, m.pos);
    if (!r) continue;
    const page = view.layout.pages[r.pageIndex]?.number ?? r.pageIndex + 1;
    out.push({ first: m.first, second: m.second, page: Number(page) || r.pageIndex + 1 });
  }
  return out;
}

function paragraphsFor({ groups, marker, endMarker, opts, shapes, cs, boldCs, titleParts }) {
  const mk = ps => ({ ps, st: 0, pageBreak: false, columnBreak: false, ecs: cs, items: [], tmp: M.newTmp() });
  const paras = [];
  const line = (ps, label, key, bold = false) => {
    const p = mk(ps);
    const text = opts.pageNumbers && key ? `${label}\t${key}` : label;
    p.items = M.mergeItems([{ t: text, cs: bold ? boldCs : cs }]);
    return p;
  };
  if (titleParts) paras.push({ ...mk(titleParts.ps), ecs: titleParts.cs, items: titleParts.text ? [{ t: titleParts.text, cs: titleParts.cs }] : [] });
  for (const g of groups) {
    if (opts.groups) paras.push(line(shapes.entry, g.label, '', true));
    for (const e of g.entries) {
      const pageText = pageList(e.pages, opts.ranges);
      paras.push(line(shapes.entry, e.key, opts.pageNumbers ? pageText : '', false));
      if (opts.seconds) {
        for (const s of e.seconds) paras.push(line(shapes.entry, `    ${s.key}`, opts.pageNumbers ? pageList(s.pages, opts.ranges) : '', false));
      }
    }
  }
  if (!paras.length) paras.push(mk(shapes.entry));
  paras[0] = { ...paras[0], items: [newBookmark(cs, marker), ...paras[0].items] };
  const last = paras.length - 1;
  paras[last] = { ...paras[last], items: [...paras[last].items, newBookmark(cs, endMarker)] };
  return paras;
}

// Replace paragraphs [start, end) of `list` with an index and settle its page numbers. -> {doc, count}.
function place(editor, doc0, { list, start, end, n, opts, title, cs, basePs, titleShape }) {
  const si = Number(list.slice(1));
  const marker = `_IdxBlock${n}_${optionFlags({ ...opts, title: !!title })}`;
  const endMarker = `_IdxEnd${n}`;
  const width = bodyWidth(editor, si);
  const ps = editor.derive(doc0.paraShapes, basePs, { left: 0, right: 0, indent: 0, before: 0, after: 0, align: 'LEFT', heading: { type: 'NONE', id: 0, level: 0 } });
  const tab = ensureTab(doc0, width, opts.leader);
  const entryPs = editor.derive(doc0.paraShapes, ps, { tabDef: tab });
  const boldCs = editor.derive(doc0.charShapes, cs, { bold: true });
  const before = M.paragraphsOf(doc0, list);
  const inBlock = pos => pos.list === list && pos.para >= start && pos.para < end;
  const titleCs = title ? editor.derive(doc0.charShapes, cs, { bold: true, size: Math.round((editor.env.cs(cs).size || 1000) * 1.4) }) : cs;
  let pages = null;
  let built = doc0;
  let count = 0;
  for (let round = 0; round < 5; round++) {
    const view = viewOf(editor, round === 0 ? doc0 : built);
    const marks = marksWithPages(view, round === 0 ? inBlock : () => false);
    const key = JSON.stringify(marks.map(m => [m.first, m.second, m.page]));
    if (round > 0 && key === pages) break;
    pages = key;
    const groups = buildIndex(marks, opts);
    const paras = paragraphsFor({ groups, marker, endMarker, opts, shapes: { entry: entryPs }, cs, boldCs,
      titleParts: title ? { ps: titleShape, cs: titleCs, text: title } : null });
    count = paras.length;
    built = M.withList(doc0, list, [...before.slice(0, start), ...paras, ...before.slice(end)]);
  }
  return { doc: built, count };
}

// Make an index at the caret. Returns an error message or null.
export function insertIndex(editor, { title = '찾아보기', seconds = true, pageNumbers = true, groups = true, ranges = true, leader = 'DASH' } = {}) {
  const pos = editor.sel.focus;
  if (!/^s\d+$/.test(pos.list)) return '찾아보기는 본문에만 넣을 수 있습니다.';
  const doc = editor.doc;
  if (!indexMarksOf(doc).some(m => m.zone === 'body' && m.first)) return '찾아보기 표시가 없습니다. 먼저 입력 → 찾아보기 표시로 표시를 넣으세요.';
  const p = M.paraAt(doc, pos);
  const empty = p.items.every(it => 't' in it && it.t === '');
  const start = empty ? pos.para : pos.para + 1;
  const end = empty ? pos.para + 1 : start;
  const cs = p.items.find(it => 't' in it)?.cs ?? p.ecs;
  const n = nextNumber(doc, BLOCK);
  const opts = { seconds, pageNumbers, groups, ranges, leader: leader || 'NONE' };
  const titleShape = title ? editor.derive(doc.paraShapes, p.ps, { align: 'CENTER', heading: { type: 'NONE', id: 0, level: 0 }, left: 0, indent: 0, before: 0, after: 600 }) : null;
  const made = place(editor, doc, { list: pos.list, start, end, n, opts, title, cs, basePs: p.ps, titleShape: titleShape ?? 0 });
  let result = made.doc;
  const paras = M.paragraphsOf(result, pos.list);
  const after = start + made.count;
  let caret;
  if (after < paras.length) caret = { list: pos.list, para: after, off: M.canonical(paras[after], 0) };
  else {
    result = M.withList(result, pos.list, [...paras, M.blankPara(p)]);
    caret = { list: pos.list, para: after, off: 0 };
  }
  editor.commit(result, { anchor: caret, focus: caret });
  return null;
}

// Make every index of the document again (one undo step). Returns the number of blocks.
export function refreshIndex(editor) {
  const blocks = findIndexBlocks(editor.doc);
  if (!blocks.length) return 0;
  let doc = editor.doc;
  const caret = { ...editor.sel.focus };
  for (const b of [...blocks].reverse()) {
    const first = M.paragraphsOf(doc, b.list)[b.start];
    const cs = first.items.find(it => 't' in it)?.cs ?? first.ecs;
    const entryPs = b.options.title ? M.paragraphsOf(doc, b.list)[b.start + 1]?.ps ?? first.ps : first.ps;
    const titleShape = b.options.title ? first.ps : 0;
    const made = place(editor, doc, { list: b.list, start: b.start, end: b.end, n: b.n, opts: b.options, title: b.options.title ? b.title : '', cs,
      basePs: entryPs, titleShape });
    doc = made.doc;
    if (caret.list === b.list && caret.para >= b.end) caret.para += made.count - (b.end - b.start);
    else if (caret.list === b.list && caret.para >= b.start) { caret.para = b.start; caret.off = 0; }
  }
  const paras = M.paragraphsOf(doc, caret.list);
  const para = Math.min(caret.para, paras.length - 1);
  const pos = { list: caret.list, para, off: Math.min(caret.off, M.paraLen(paras[para])) };
  editor.commit(doc, { anchor: pos, focus: pos });
  return blocks.length;
}

// ----------------------------------------------------------------------- UI --

export function setupIndexUi({ editor, toast }) {
  // 입력 > 찾아보기 표시
  const mark = () => {
    const near = editor.indexMarkNear();
    const cur = near?.item;
    let seed = '';
    if (!cur && !M.collapsed(editor.sel)) {
      const [s, e] = M.orderedSel(editor.sel);
      if (s.list === e.list && s.para === e.para) seed = M.textOf(M.paraAt(editor.doc, s), s.off, e.off, true).replace(/\s+/g, ' ').trim();
    }
    const first = h('input', { id: 'ix-first', type: 'text', value: cur ? cur.first : seed.slice(0, KEY_MAX), spellcheck: 'false', autocomplete: 'off' });
    const second = h('input', { id: 'ix-second', type: 'text', value: cur ? cur.second : '', spellcheck: 'false', autocomplete: 'off' });
    const count = h('div', { class: 'info', id: 'ix-info', text: `문서에 찾아보기 표시가 ${indexMarksOf(editor.doc).length}개 있습니다.` });
    openDialog(editor, {
      id: 'indexmark-dialog', title: cur ? '찾아보기 표시 고치기' : '찾아보기 표시', okLabel: cur ? '고치기' : '넣기',
      rows: [row('첫째 키', first), row('둘째 키', second), count],
      onApply: () => (cur ? editor.editIndexMark(cur.c, { first: first.value.trim(), second: second.value.trim() })
        : editor.insertIndexMark({ first: first.value.trim(), second: second.value.trim() })),
    });
    first.focus();
    first.select();
  };

  // 입력 > 찾아보기 만들기
  const make = () => {
    const title = h('input', { id: 'ix-title', type: 'text', value: '찾아보기' });
    const seconds = h('input', { id: 'ix-seconds', type: 'checkbox', checked: true });
    const pages = h('input', { id: 'ix-pages', type: 'checkbox', checked: true });
    const groups = h('input', { id: 'ix-groups', type: 'checkbox', checked: true });
    const ranges = h('input', { id: 'ix-ranges', type: 'checkbox', checked: true });
    const leader = h('select', { id: 'ix-leader' }, h('option', { value: 'DASH', text: '점선 ···' }), h('option', { value: 'SOLID', text: '실선' }),
      h('option', { value: 'DOT', text: '파선' }), h('option', { value: 'NONE', text: '없음' }));
    const n = indexMarksOf(editor.doc).filter(m => m.zone === 'body' && m.first).length;
    openDialog(editor, {
      id: 'index-dialog', title: '찾아보기 만들기', okLabel: '만들기',
      rows: [row('제목', title), row('둘째 키 넣기', seconds), row('쪽 번호 넣기', pages), row('연속 쪽 묶기(3–5)', ranges), row('글자 묶음 머리글', groups), row('채움 모양', leader),
        h('div', { class: 'info', id: 'ix-count', text: n ? `${n}개의 찾아보기 표시를 찾았습니다.` : '찾아보기 표시가 없습니다.' })],
      onApply: () => insertIndex(editor, { title: title.value.trim(), seconds: seconds.checked, pageNumbers: pages.checked, groups: groups.checked,
        ranges: ranges.checked, leader: leader.value }),
    });
  };

  const refresh = () => {
    const k = refreshIndex(editor);
    toast(k ? `찾아보기 ${k}개를 새로 고쳤습니다.` : '새로 고칠 찾아보기가 없습니다. 찾아보기 만들기로 먼저 만드세요.', k ? 'info' : 'error');
    editor.focus();
  };

  editor.indexUi = { mark, make, refresh };
  return editor.indexUi;
}
