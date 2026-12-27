// Copies of parts of the document (붙여넣기 of objects, 쪽 복제): the items with new identities. A copied control or
// paragraph remembers in `copyOf` the key of the one it was made from: on saving, the server copies the stored object
// itself (app/clone.py), so what the model does not show comes along.

import * as M from './model.js';
import { finalItems, isMark } from './trackmodel.js';
import { newOid } from './objects.js';

// Controls that can be made again. 'other' (an unknown control of the file) and marks are not.
export const COPYABLE = new Set(['table', 'picture', 'shape', 'equation', 'ole', 'form', 'dutmal', 'compose', 'footnote',
  'endnote', 'autoNum', 'comment', 'newNum', 'pageHiding']);
const DROPPED = new Set(['bookmark', 'indexMark', 'marker']); // (names must stay unique; marks stay with the original)
export const NOTE_ZONES = new Set(['header', 'footer', 'footnote', 'endnote', 'master']);
const MAX_DEPTH = 30;

// The server's key of an item, list or paragraph, or of what it was copied from; null for one made here.
export function sourceKey(x, keyOfTmp) {
  const k = x.c ?? x.key;
  if (typeof k === 'string' && !k.startsWith('~')) return k;
  return (x.tmp && keyOfTmp.get(x.tmp)) || x.copyOf || null;
}

// {item(it), paragraphs(list, {nested}), finish(items)} for one copy (one paste, one page): the maps of new instance
// ids are shared, so connect lines and linked charts copied with their objects follow the copies (`finish`).
// keyOfTmp: the editor's; formNames: the names taken; foreign: the items come from another document.
export function makeCloner({ keyOfTmp = new Map(), formNames = new Set(), foreign = false, keepMarks = false } = {}) {
  const oids = new Map();
  const tids = new Map();
  const made = [];

  const oid = old => {
    if (!oids.has(old)) oids.set(old, newOid());
    return oids.get(old);
  };

  function renewShape(sh) {
    if (!sh || typeof sh !== 'object') return;
    if (sh.oid) sh.oid = oid(sh.oid);
    for (const c of sh.children || []) renewShape(c);
  }

  function formName(name) {
    if (!formNames.has(name)) { formNames.add(name); return name; }
    const stem = name.replace(/\d+$/, '') || name;
    let n = 1;
    while (formNames.has(`${stem}${n}`)) n += 1;
    formNames.add(`${stem}${n}`);
    return `${stem}${n}`;
  }

  // `it` with new identities (`copy: false`: no copyOf, it is built from the model).
  function item(it, { copy = true } = {}) {
    const c = structuredClone({ ...it, lists: undefined, sources: undefined, origin: undefined });
    for (const k of ['lists', 'sources', 'origin', 'key', 'copyOf', 'lines']) delete c[k];
    const src = copy ? sourceKey(it, keyOfTmp) : null;
    const tmp = M.newTmp();
    c.tmp = tmp;
    c.c = `~${tmp}`;
    if (src) c.copyOf = src;
    if (c.oid) c.oid = oid(c.oid);
    if (c.kind === 'shape') renewShape(c.shape);
    if (c.kind === 'table' && c.tid) {
      tids.set(c.tid, newOid());
      c.tid = tids.get(c.tid);
    }
    if (c.kind === 'form' && typeof c.name === 'string') {
      const before = c.name;
      c.name = formName(before);
      // (one button of a radio group is chosen: the original keeps the choice)
      if (c.form === 'radio' && c.radioGroupName && before !== c.name) c.value = 'UNCHECKED';
    }
    if (it.lists) {
      c.lists = it.lists.map(l => {
        const nl = { ...l, tmp: M.newTmp(), paragraphs: paragraphs(l.paragraphs) };
        const from = sourceKey(l, keyOfTmp);
        delete nl.key;
        delete nl.copyOf;
        if (from) nl.copyOf = from;
        return nl;
      });
    }
    if (it.sources) c.sources = it.sources.map(x => item(x)); // grouping (js/draw3.js): an unsaved group
    if (it.origin) c.origin = { ...it.origin, group: item(it.origin.group) };
    made.push(c);
    return c;
  }

  // The paragraphs of a list (or the body paragraphs of a page: `nested: false`), copied. Text a tracked change deleted
  // is left out; so are bookmarks, marks and memos.
  function paragraphs(list, { nested = true } = {}) {
    const open = [];
    return list.map(p => {
      const out = { ...p, tmp: M.newTmp(), items: [] };
      const from = sourceKey(p, keyOfTmp);
      delete out.key;
      delete out.lines;
      delete out.lineSig;
      delete out.copyOf;
      if (nested && from) out.copyOf = from;
      for (const it of finalItems(p)) {
        if ('t' in it) { out.items.push({ ...it }); continue; }
        if (M.STICKY.has(it.kind) && !(nested && (it.kind === 'newNum' || it.kind === 'pageHiding'))) continue;
        if (isMark(it) || (!keepMarks && DROPPED.has(it.kind))) continue;
        if (it.kind === 'fieldBegin') {
          if (it.fieldType === 'MEMO' && !keepMarks) { open.push(null); continue; }
          const c = item(it, { copy: nested });
          open.push(c.tmp);
          out.items.push(c);
        } else if (it.kind === 'fieldEnd') {
          const begin = open.pop();
          if (begin === null) continue;
          const c = item(it, { copy: nested });
          if (begin) c.begin = begin;
          out.items.push(c);
        } else {
          out.items.push(item(it, { copy: nested || COPYABLE.has(it.kind) }));
        }
      }
      return out;
    });
  }

  // After everything was copied: connect lines and linked charts name the copies of what they were tied to. A connect
  // line whose object was not copied is let go; a chart copied without its table keeps following that table (in another
  // document it keeps its data only).
  function finish() {
    const shape = sh => {
      if (!sh || typeof sh !== 'object') return;
      if (sh.type === 'connectLine') {
        for (const end of ['start', 'end']) {
          const ref = sh[end]?.ref;
          if (ref) sh[end] = oids.has(ref) ? { ...sh[end], ref: oids.get(ref) } : null;
        }
      }
      for (const c of sh.children || []) shape(c);
    };
    for (const c of made) {
      if (c.kind === 'shape') shape(c.shape);
      const link = c.chart?.link;
      if (!link) continue;
      if (tids.has(link.table)) c.chart.link = { ...link, table: tids.get(link.table) };
      else if (foreign) delete c.chart.link;
    }
  }

  return { item, paragraphs, finish };
}

export function formNamesOf(doc) {
  const names = new Set();
  for (const [, at] of M.indexOf(doc).ctrls) {
    const it = M.paragraphsOf(doc, at.list)[at.para].items[at.item];
    if (it.kind === 'form' && it.name) names.add(it.name);
  }
  return names;
}

// Why `items` cannot go into the list `list` of `doc` (한글 has no note in a header, a note or a 바탕쪽, and no hidden
// comment in one), or null.
export function placementProblem(doc, list, items) {
  const zone = M.indexOf(doc).lists.get(list)?.zone || 'body';
  const ancestry = M.ancestry(doc, list);
  const inComment = ancestry.some(l => l.parent && M.paraAt(doc, l.parent).items[l.parent.item]?.kind === 'comment');
  let problem = null;
  const walk = (its, notes, comment, depth) => {
    for (const it of its) {
      if (problem || 't' in it) continue;
      const note = it.kind === 'footnote' || it.kind === 'endnote';
      if (note && notes) problem = '머리말·꼬리말·각주·미주·바탕쪽 안에는 각주/미주를 붙일 수 없습니다.';
      else if (it.kind === 'comment' && comment) problem = '숨은 설명 안에는 숨은 설명을 붙일 수 없습니다.';
      else if (depth > MAX_DEPTH && it.lists?.length) problem = '표나 글상자가 너무 깊게 겹쳐 붙일 수 없습니다.';
      for (const l of it.lists || []) {
        for (const p of l.paragraphs) walk(p.items, notes || note, comment || it.kind === 'comment', depth + 1);
      }
    }
  };
  walk(items, NOTE_ZONES.has(zone), inComment, ancestry.length);
  return problem;
}

// -- the clipboard --

const MAX_CLIP = 20 * 1024 * 1024;
const CLIP_NAME = /^[0-9a-z]{16,64}$/;

export function newClipName() {
  return [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, '0')).join('');
}

// The editor's clipboard entry, or null. Any web page may put this type on the clipboard: everything is checked, and
// `chunks` is null unless it is a well-formed fragment.
export function parseClip(raw) {
  if (typeof raw !== 'string' || !raw || raw.length > MAX_CLIP) return null;
  let v;
  try { v = JSON.parse(raw); } catch (err) { return null; }
  if (!v || typeof v !== 'object') return null;
  const int = n => Number.isInteger(n) && n >= 0 && n < 1e9;
  const itemsOk = (items, depth) => depth <= 32 && Array.isArray(items) && items.every(it => {
    if (!it || typeof it !== 'object' || !int(it.cs)) return false;
    if ('t' in it) return typeof it.t === 'string';
    return typeof it.kind === 'string' && !M.STICKY.has(it.kind) && (it.lists === undefined ||
      (Array.isArray(it.lists) && it.lists.every(l => l && Array.isArray(l.paragraphs) && l.paragraphs.length &&
        l.paragraphs.every(p => p && int(p.ps) && int(p.st) && itemsOk(p.items, depth + 1)))));
  });
  let chunks = null;
  if (Array.isArray(v.chunks) && v.chunks.length && v.chunks.length <= 100000 && v.chunks.every(c => itemsOk(c, 0))) {
    chunks = v.chunks;
  }
  const shapes = chunks && Array.isArray(v.paraShapes) && v.paraShapes.length === chunks.length &&
    v.paraShapes.every(s => s && int(s.ps) && int(s.st)) ? v.paraShapes : null;
  return {
    doc: typeof v.doc === 'string' ? v.doc : null, origin: typeof v.origin === 'string' ? v.origin : null,
    shapes: v.shapes, clip: typeof v.clip === 'string' && CLIP_NAME.test(v.clip) ? v.clip : null,
    cut: v.cut === true, chunks, paraShapes: shapes,
  };
}

// Whether every shape id of the fragment exists in the document's definitions.
export function shapesExist(doc, clip) {
  const ok = its => its.every(it => it.cs < doc.charShapes.length && (it.lists || []).every(l =>
    l.paragraphs.every(p => p.ps < doc.paraShapes.length && ok(p.items))));
  return clip.chunks.every(ok) && (clip.paraShapes || []).every(s => s.ps < doc.paraShapes.length);
}

export const hasControls = chunks => chunks.some(items => items.some(it => !('t' in it)));

// The fragment as the server keeps it for other documents: no deleted text, no change marks.
export function clipParagraphs(chunks, shapes) {
  const paras = list => list.map(p => ({ ps: p.ps, st: p.st, ecs: p.ecs, pageBreak: false, columnBreak: false, items: items(p) }));
  const items = p => finalItems(p).filter(it => !isMark(it)).map(it => (it.lists
    ? { ...it, lists: it.lists.map(l => ({ ...l, paragraphs: paras(l.paragraphs) })) } : it));
  return chunks.map((its, i) => ({ ...shapes[i], ecs: its.length ? its[its.length - 1].cs : 0, pageBreak: false,
    columnBreak: false, items: items({ items: its }) }));
}
