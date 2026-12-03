// 차례 만들기 / 차례 새로 고침: a table of contents made of ordinary paragraphs.
//
// Format [추정]: the public format description has no table-of-contents control (the file header only has a flag
// "차례 필드 컨트롤 포함"), so a generated 차례 is the same thing in HWPX and HWP 5.0:
//   * every entry is a paragraph "<indent><number> <title>⇥<page>" whose paragraph shape has a RIGHT tab at the
//     text width with a dot leader (tab definitions: model.tabDefs, see the 탭 설정 section of docs/editor-notes.md), left margin 0 (levels are indented with spaces);
//   * each entry is a hyperlink (HYPERLINK field) to a bookmark `_Toc<n>` placed at the start of the heading (or
//     caption), so Ctrl+click follows it in the editor and in 한글;
//   * the first entry also holds a marker bookmark `_TocBlock<n>_<kind><levels><flags>` (kind H headings / T tables /
//     F figures, flags p page numbers, l links, d dot leader) that lets 차례 새로 고침 find the block and make it
//     again with the same options. A block ends at the first paragraph that is not an entry (a link to a `_Toc` bookmark, or the first entry's paragraph shape,
//     which no other paragraph has because of its tab definition).
// Page numbers come from the editor's layout (the page number as printed); they are made again until they are stable,
// because the 차례 itself moves what follows it.

import * as M from './model.js';
import { layoutDocument, makeEnv, geometry } from './layout.js';
import { headingsOf, plainText, firstLine, pageNumberOf } from './outline.js';
import { h, row, open as openDialog } from './dlgkit.js';

const MARKER = /^_TocBlock(\d+)_([HTF])(\d)([pld]*)$/;
const TOC_NAME = /^_Toc(\d+)$/;
const KIND_LABEL = { H: '제목 차례', T: '표 차례', F: '그림 차례' };

const isTocLink = it => it.kind === 'fieldBegin' && it.fieldType === 'HYPERLINK' && /^#_Toc\d+$/.test(it.target || '');

function bookmarkItems(doc) {
  const out = [];
  for (const [list, info] of M.indexOf(doc).lists) {
    info.paragraphs.forEach((p, para) => {
      for (const it of p.items) if (!('t' in it) && it.kind === 'bookmark') out.push({ it, list, para, p });
    });
  }
  return out;
}

export const nextNumber = (doc, re, group = 1) => 1 + Math.max(0, ...bookmarkItems(doc).map(b => Number((re.exec(b.it.name || '') || [])[group]) || 0));
export const newBookmark = (cs, name) => { const tmp = M.newTmp(); return { tmp, c: `~${tmp}`, cs, kind: 'bookmark', name }; };

// Entries of a kind: [{list, para, level, text, number}] with the paragraph (`p`) a bookmark has to go into.
function entriesOf(editor, kind, maxLevel) {
  if (kind === 'H') return headingsOf(editor).filter(x => x.level <= maxLevel).map(x => ({ ...x, indent: x.level - 1 }));
  const want = kind === 'T' ? 'table' : 'picture';
  const out = [];
  const visit = (paragraphs, listId) => {
    paragraphs.forEach((p, para) => {
      for (const it of p.items) {
        if ('t' in it) continue;
        if (it.kind === want && it.caption && it.lists?.[it.caption.list]) {
          const capList = `${it.c}:${it.caption.list}`;
          const cp = it.lists[it.caption.list].paragraphs[0];
          const text = cp ? plainText(cp, editor.env) : '';
          const rec = firstLine(editor, capList, 0) || firstLine(editor, listId, para);
          if (text) out.push({ list: capList, para: 0, level: 1, indent: 0, text, number: '', p: cp, page: rec ? pageNumberOf(editor, rec.pageIndex) : 1 });
        }
      }
    });
  };
  editor.doc.sections.forEach((sec, si) => visit(sec.paragraphs, `s${si}`));
  return out;
}

// The tab definition id with one RIGHT item at `pos` and a dot leader (made when missing).
export function ensureTab(doc, pos, leader) {
  const defs = doc.tabDefs || (doc.tabDefs = []);
  let k = defs.findIndex(t => !t.autoLeft && !t.autoRight && t.tabs?.length === 1 && t.tabs[0].pos === pos &&
    t.tabs[0].type === 'RIGHT' && t.tabs[0].leader === leader);
  if (k < 0) {
    k = defs.length;
    defs.push({ id: k, autoLeft: false, autoRight: false, tabs: [{ pos, type: 'RIGHT', leader }] });
  }
  return k;
}

// The shape of a table-of-contents line, derived from paragraph shape `base`.
function entryShape(editor, doc, base, width, leader) {
  const tab = ensureTab(doc, width, leader);
  return editor.derive(doc.paraShapes, base, { tabDef: tab, left: 0, right: 0, indent: 0, before: 0, after: 0, align: 'LEFT',
    heading: { type: 'NONE', id: 0, level: 0 } });
}

export function bodyWidth(editor, si) {
  return Math.round(geometry(editor.doc.sections[si]).body.w);
}

// Add a `_Toc` bookmark to every entry paragraph that has none; returns the new doc and the entries with `name`.
function withTargets(doc, entries) {
  let next = nextNumber(doc, TOC_NAME);
  const out = [];
  for (const e of entries) {
    const p = M.paraAt(doc, { list: e.list, para: e.para });
    const have = p.items.find(it => !('t' in it) && it.kind === 'bookmark' && TOC_NAME.test(it.name || ''));
    if (have) { out.push({ ...e, name: have.name, c: have.c }); continue; }
    const name = `_Toc${String(next++).padStart(6, '0')}`;
    const bm = newBookmark(p.items.find(it => 't' in it)?.cs ?? p.ecs, name);
    const at = M.canonical(p, 0);
    doc = M.withPara(doc, e.list, e.para, M.replaceInPara(p, at, at, [bm]));
    out.push({ ...e, name, c: bm.c });
  }
  return { doc, entries: out };
}

// The entry paragraphs of one block. `marker` is the marker bookmark's name (put into the first paragraph).
function entryParagraphs({ entries, opts, ps, cs, marker, pages }) {
  const paras = [];
  const mk = () => ({ ps, st: 0, pageBreak: false, columnBreak: false, ecs: cs, items: [], tmp: M.newTmp() });
  entries.forEach((e, k) => {
    const p = mk();
    const items = [];
    if (k === 0) items.push(newBookmark(cs, marker));
    let fieldEnd = null;
    if (opts.links) {
      const tb = M.newTmp();
      const te = M.newTmp();
      items.push({ tmp: tb, c: `~${tb}`, cs, kind: 'fieldBegin', fieldType: 'HYPERLINK', target: `#${e.name}`, name: '' });
      fieldEnd = { tmp: te, c: `~${te}`, cs, kind: 'fieldEnd', begin: tb };
    }
    const label = `${'   '.repeat(e.indent)}${e.number ? `${e.number} ` : ''}${e.text}`.slice(0, 300);
    items.push({ t: label, cs });
    if (opts.pageNumbers) items.push({ t: `\t${pages.get(e.c) ?? e.page ?? 1}`, cs });
    if (fieldEnd) items.push(fieldEnd);
    p.items = M.mergeItems(items);
    paras.push(p);
  });
  if (!paras.length) {
    const p = mk();
    p.items = [newBookmark(cs, marker)];
    paras.push(p);
  }
  return paras;
}

const flagsOf = opts => `${opts.pageNumbers ? 'p' : ''}${opts.links ? 'l' : ''}${opts.leader !== 'NONE' ? 'd' : ''}`;

function parseMarker(name) {
  const m = MARKER.exec(name || '');
  return m ? { n: Number(m[1]), kind: m[2], levels: Number(m[3]), opts: { pageNumbers: m[4].includes('p'), links: m[4].includes('l'), leader: m[4].includes('d') ? 'DASH' : 'NONE' } } : null;
}

// Find the blocks of the document: [{list, start, end (exclusive), marker, ...parsed options, ps}].
export function findBlocks(doc) {
  const blocks = [];
  doc.sections.forEach((sec, si) => {
    const list = `s${si}`;
    for (let i = 0; i < sec.paragraphs.length; i++) {
      const p = sec.paragraphs[i];
      const mk = p.items.find(it => !('t' in it) && it.kind === 'bookmark' && MARKER.test(it.name || ''));
      if (!mk) continue;
      let end = i + 1;
      while (end < sec.paragraphs.length) {
        const q = sec.paragraphs[end];
        const isEntry = q.items.some(isTocLink) || q.ps === p.ps; // the shape (with its tab definition) is the block's own
        if (!isEntry || q.items.some(it => !('t' in it) && it.kind === 'bookmark' && MARKER.test(it.name || ''))) break;
        end++;
      }
      blocks.push({ list, si, start: i, end, marker: mk.name, ps: p.ps, ...parseMarker(mk.name) });
      i = end - 1;
    }
  });
  return blocks;
}

// An editor-like view (doc, env, layout) of `doc`, for reading headings and pages out of a document that is not shown.
export function viewOf(editor, doc) {
  if (doc === editor.doc) return editor;
  const env = makeEnv(doc, { binUrl: editor.binUrl });
  return { doc, env, layout: layoutDocument(doc, env), binUrl: editor.binUrl };
}

// Layout of `doc` → Map(control id of an entry's bookmark → page number as printed).
function pagesOf(editor, doc, entries) {
  const view = viewOf(editor, doc);
  const index = M.indexOf(doc);
  const out = new Map();
  for (const e of entries) {
    const loc = index.ctrls.get(e.c);
    const rec = loc && firstLine(view, loc.list, loc.para);
    if (rec) out.set(e.c, pageNumberOf(view, rec.pageIndex));
  }
  return out;
}

// Replace paragraphs [start, end) of `list` with a table of contents and settle its page numbers.
// Returns {doc, count, first} for the new paragraphs.
function place(editor, doc0, { list, start, end, kind, levels, opts, marker, cs, basePs, extraBefore = [] }) {
  const si = Number(list.slice(1));
  const { doc, entries } = withTargets(doc0, entriesOf(viewOf(editor, doc0), kind, levels));
  // paragraph indexes in `doc` equal the ones of doc0 (bookmarks only go into existing paragraphs)
  const width = bodyWidth(editor, si);
  const ps = entryShape(editor, doc, basePs, width, opts.leader);
  const before = M.paragraphsOf(doc, list);
  let pages = new Map(entries.map(e => [e.c, e.page ?? 1]));
  let built = doc;
  let count = 0;
  for (let round = 0; round < 5; round++) {
    const paras = entryParagraphs({ entries, opts, ps, cs, marker, pages });
    count = paras.length;
    built = M.withList(doc, list, [...before.slice(0, start), ...extraBefore, ...paras, ...before.slice(end)]);
    const now = pagesOf(editor, built, entries);
    const same = entries.every(e => (now.get(e.c) ?? pages.get(e.c)) === pages.get(e.c));
    if (same) break;
    pages = new Map(entries.map(e => [e.c, now.get(e.c) ?? pages.get(e.c)]));
  }
  return { doc: built, count, first: start + extraBefore.length, entries: entries.length };
}

const emptyPara = p => p.items.every(it => ('t' in it && it.t === '') );

// Make a table of contents at the caret. Returns an error message or null.
export function insertToc(editor, { kind = 'H', levels = 3, pageNumbers = true, links = true, leader = 'DASH', title = '차례' } = {}) {
  const pos = editor.sel.focus;
  if (!/^s\d+$/.test(pos.list)) return '차례는 본문에만 넣을 수 있습니다.';
  const doc = editor.doc;
  const p = M.paraAt(doc, pos);
  const list = pos.list;
  const replace = emptyPara(p);
  const start = replace ? pos.para : pos.para + 1;
  const end = replace ? pos.para + 1 : start;
  const cs = p.items.find(it => 't' in it)?.cs ?? p.ecs;
  const opts = { pageNumbers, links, leader: leader || 'NONE' };
  const marker = `_TocBlock${nextNumber(doc, MARKER)}_${kind}${levels}${flagsOf(opts)}`;
  const extra = [];
  if (title) {
    const sizeCs = editor.derive(doc.charShapes, cs, { bold: true, size: Math.round((editor.env.cs(cs).size || 1000) * 1.4) });
    const psTitle = editor.derive(doc.paraShapes, p.ps, { align: 'CENTER', heading: { type: 'NONE', id: 0, level: 0 }, left: 0, indent: 0, before: 0, after: 600 });
    extra.push({ ps: psTitle, st: 0, pageBreak: false, columnBreak: false, ecs: sizeCs, items: [{ t: title, cs: sizeCs }], tmp: M.newTmp() });
  }
  const made = place(editor, doc, { list, start, end, kind, levels, opts, marker, cs, basePs: p.ps, extraBefore: extra });
  const after = start + extra.length + made.count;
  const lastList = M.paragraphsOf(made.doc, list);
  let result = made.doc;
  let caret;
  if (after < lastList.length) caret = { list, para: after, off: M.canonical(lastList[after], 0) };
  else {
    const blank = M.blankPara(p);
    result = M.withList(result, list, [...lastList, blank]);
    caret = { list, para: after, off: 0 };
  }
  editor.commit(result, { anchor: caret, focus: caret });
  return null;
}

// Make every table of contents of the document again (one undo step). Returns the number of blocks refreshed.
export function refreshToc(editor) {
  const blocks = findBlocks(editor.doc);
  if (!blocks.length) return 0;
  let doc = editor.doc;
  const caret = { ...editor.sel.focus };
  // from the last block to the first: the paragraph indexes of the earlier ones stay valid
  for (const b of [...blocks].reverse()) {
    const first = M.paragraphsOf(doc, b.list)[b.start];
    const cs = first.items.find(it => 't' in it)?.cs ?? first.ecs;
    const made = place(editor, doc, { list: b.list, start: b.start, end: b.end, kind: b.kind, levels: b.levels, opts: b.opts,
      marker: b.marker, cs, basePs: first.ps });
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

// -- UI -------------------------------------------------------------------------------------------------------------

export function setupTocUi({ editor, toast, $ }) {
  const dialog = () => {
    const kind = h('select', { id: 'toc-kind' }, ...Object.entries(KIND_LABEL).map(([v, t]) => h('option', { value: v, text: t })));
    const levels = h('select', { id: 'toc-levels' }, ...[1, 2, 3, 4, 5, 6, 7].map(n => h('option', { value: String(n), text: `${n}수준까지`, selected: n === 3 })));
    const pages = h('input', { id: 'toc-pages', type: 'checkbox', checked: true });
    const links = h('input', { id: 'toc-links', type: 'checkbox', checked: true });
    const leader = h('select', { id: 'toc-leader' }, h('option', { value: 'DASH', text: '점선 ···' }), h('option', { value: 'SOLID', text: '실선' }),
      h('option', { value: 'DOT', text: '파선' }), h('option', { value: 'NONE', text: '없음' }));
    const title = h('input', { id: 'toc-title', type: 'text', value: '차례' });
    const info = h('div', { class: 'info', id: 'toc-info' });
    const sync = () => {
      levels.closest('label').hidden = kind.value !== 'H';
      const n = entriesOf(editor, kind.value, Number(levels.value)).length;
      info.textContent = n ? `${n}개의 항목을 찾았습니다.` : kind.value === 'H' ? '개요 수준이나 개요 스타일(개요 1…7)을 쓴 제목이 아직 없습니다.' : '캡션이 달린 개체가 아직 없습니다.';
    };
    kind.addEventListener('change', sync);
    levels.addEventListener('change', sync);
    openDialog(editor, {
      id: 'toc-dialog', title: '차례 만들기', okLabel: '만들기',
      rows: [row('차례 종류', kind), row('제목 수준', levels), row('차례 제목', title),
        row('쪽 번호 넣기', pages), row('하이퍼링크', links), row('채움 모양', leader), info],
      onApply: () => insertToc(editor, { kind: kind.value, levels: Number(levels.value), pageNumbers: pages.checked,
        links: links.checked, leader: leader.value, title: title.value.trim() }),
    });
    sync();
  };
  const refresh = () => {
    const n = refreshToc(editor);
    toast(n ? `차례 ${n}개를 새로 고쳤습니다.` : '새로 고칠 차례가 없습니다. 차례 만들기로 먼저 만드세요.', n ? 'info' : 'error');
    editor.focus();
  };
  for (const [id, fn] of [['#vw-toc', dialog], ['#vw-toc-refresh', refresh]]) {
    const b = $(id);
    if (!b) continue;
    b.addEventListener('mousedown', e => e.preventDefault());
    b.addEventListener('click', fn);
  }
  editor.tocUi = { dialog, refresh };
  return editor.tocUi;
}
