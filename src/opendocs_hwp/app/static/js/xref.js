// 상호 참조 (cross reference, 한글's %xrf field / HWPX fieldBegin type="CROSSREF").
//
// A cross reference is a computed field (docfields.js) whose text is made from a bookmark: the page it is on, its
// number (표 3, 각주 번호, 제목 번호), its text, or 위/아래 (is it before or after the reference). The field is made
// again after every change, so the page and the number follow the layout, and a reference to something that is gone
// shows 오류 in red.
//
// Targets other than 책갈피 get a hidden bookmark `_Ref<n>` of their own (the way the TOC makes `_Toc<n>`): the
// caption of a table / picture / equation (at the start of the caption paragraph), a footnote / endnote (right before
// its mark), a heading (at the start of its paragraph).
//
// Command [추정]: the public description only has the field's id. This editor writes the same `key:wstring:<n>:<value>`
// parameter list 한글 uses for 누름틀:
//   Crossref:set:<len>:Kind:wstring:<n>:<kind> Target:wstring:<n>:<bookmark> Show:wstring:<n>:<page|number|text|pos>
// kind: bookmark table picture equation footnote endnote heading; Target is the name of the bookmark.

import * as M from './model.js';
import { caretRect } from './layout.js';
import { headingsOf, plainText } from './outline.js';
import { bookmarksOf } from './marks.js';
import { h, row, open as openDialog } from './dlgkit.js';

export const XREF_PREFIX = 'Crossref:set:';
export const KINDS = [['bookmark', '책갈피'], ['table', '표'], ['picture', '그림'], ['equation', '수식'], ['footnote', '각주'],
  ['endnote', '미주'], ['heading', '제목']];
export const SHOW = [['page', '쪽 번호'], ['number', '번호'], ['text', '내용'], ['pos', '위/아래']];
const REF_NAME = /^_Ref(\d+)$/;

// ------------------------------------------------------------------ command --

export function buildCommand({ kind, target, show }) {
  const part = (k, v) => `${k}:wstring:${v.length}:${v} `;
  const body = part('Kind', kind) + part('Target', target) + part('Show', show);
  return `${XREF_PREFIX}${body.length}:${body} `;
}

export function parseCommand(command) {
  const src = String(command || '');
  if (!src.startsWith(XREF_PREFIX)) return null;
  const colon = src.indexOf(':', XREF_PREFIX.length);
  if (colon < 0) return null;
  const out = {};
  let at = colon + 1;
  while (at < src.length) {
    const m = /^([A-Za-z]+):wstring:(\d+):/.exec(src.slice(at));
    if (!m) break;
    const start = at + m[0].length;
    out[m[1]] = src.slice(start, start + Number(m[2]));
    at = start + Number(m[2]) + 1; // the space after a value
  }
  return out.Kind && out.Target && out.Show ? { kind: out.Kind, target: out.Target, show: out.Show } : null;
}

// ------------------------------------------------------------------- values --

const BROKEN = { text: '오류! 참조 대상을 찾을 수 없습니다.', broken: true };
const brokenWith = why => ({ text: `오류! ${why}`, broken: true });

// A path that orders positions of the whole document (nested lists included).
function orderPath(doc, pos) {
  const chain = M.ancestry(doc, pos.list).slice().reverse();
  const path = [chain[0]?.sec ?? 0];
  chain.forEach((info, i) => {
    if (i === 0 || !info.parent) return;
    const p = M.paragraphsOf(doc, info.parent.list)[info.parent.para];
    path.push(info.parent.para, M.offsetOfItem(p, info.parent.item), info.parent.k);
  });
  path.push(pos.para, pos.off);
  return path;
}

function before(a, b) {
  for (let i = 0; i < Math.min(a.length, b.length); i++) if (a[i] !== b[i]) return a[i] < b[i];
  return a.length < b.length;
}

// The page number as printed of the line a position is on (the first line of the paragraph the position's control
// is in when the position itself has no line, e.g. inside a table cell that is laid out as a whole).
function pageOf(ctx, doc, pos) {
  let at = pos;
  for (let guard = 0; at && guard < 8; guard++) {
    const r = caretRect(ctx.layout, at);
    if (r) return ctx.layout.pages[r.pageIndex]?.number ?? r.pageIndex + 1;
    const info = M.indexOf(doc).lists.get(at.list);
    if (!info?.parent) return null;
    const p = M.paragraphsOf(doc, info.parent.list)[info.parent.para];
    at = { list: info.parent.list, para: info.parent.para, off: M.offsetOfItem(p, info.parent.item) };
  }
  return null;
}

// The text of a paragraph from item `from` on, with auto numbers written out.
function textFrom(p, env, off) {
  return plainText({ ...p, items: M.sliceItems(p.items, off, M.paraLen(p)) }, env);
}

// "표 3": the text of the paragraph up to its first auto number, that number included.
function labelThroughNumber(p, env) {
  let s = '';
  for (const it of p.items) {
    if ('t' in it) s += it.t;
    else if (it.kind === 'autoNum') return `${s}${env.labels.get(it.c) || ''}`.replace(/[\t\n]+/g, ' ').trim();
  }
  return null;
}

// The item that follows the bookmark at `pos` (skipping other bookmarks), or null.
function itemAfter(p, off) {
  let pos = 0;
  for (const it of p.items) {
    if (pos >= off && !('t' in it) && it.kind !== 'bookmark') return it;
    if (pos >= off && 't' in it) return null;
    pos += M.itemLen(it);
  }
  return null;
}

const clip = (s, n = 200) => (s.length > n ? `${s.slice(0, n)}…` : s);

// What the field `t` ({list, para, span, p}) shows: {text, broken?}.
export function computeXref(ctx, t) {
  const ref = parseCommand(t.span.begin.command);
  if (!ref) return null;
  const { doc, env } = ctx;
  if (!ctx.bookmarks) ctx.bookmarks = new Map(bookmarksOf(doc).map(b => [b.name, b]));
  const bm = ctx.bookmarks.get(ref.target);
  if (!bm) return BROKEN;
  const p = M.paragraphsOf(doc, bm.pos.list)[bm.pos.para];
  if (!p) return BROKEN;
  switch (ref.show) {
    case 'page': {
      const n = ctx.layout ? pageOf(ctx, doc, bm.pos) : null;
      return n === null ? brokenWith('쪽을 알 수 없습니다.') : { text: String(n) };
    }
    case 'pos': {
      const here = orderPath(doc, { list: t.list, para: t.para, off: t.span.from });
      return { text: before(orderPath(doc, bm.pos), here) ? '위' : '아래' };
    }
    case 'number': {
      const note = itemAfter(p, bm.pos.off);
      if (note && (note.kind === 'footnote' || note.kind === 'endnote')) return { text: env.noteText.get(note.c) || '' }; // without 장식 문자 [추정]
      const label = labelThroughNumber(p, env);
      if (label) return { text: clip(label) };
      const prefix = env.prefixes.get(p);
      if (prefix && prefix.text) return { text: prefix.text.trim() };
      return brokenWith('번호가 없습니다.');
    }
    default: {
      const note = itemAfter(p, bm.pos.off);
      if (note && note.lists?.[0]) return { text: clip(note.lists[0].paragraphs.map(q => plainText(q, env)).join(' ')) };
      return { text: clip(textFrom(p, env, bm.pos.off)) };
    }
  }
}

// ------------------------------------------------------------------ targets --

const nextRefNumber = doc => 1 + Math.max(0, ...bookmarksOf(doc).map(b => Number((REF_NAME.exec(b.name) || [])[1]) || 0));

// The things of `kind` a reference can point at: [{label, where: {list, para, off}, name: existing bookmark or ''}].
export function targetsOf(editor, kind) {
  const doc = editor.doc;
  const env = editor.env;
  const out = [];
  const refAt = (list, para, off) => {
    const p = M.paragraphsOf(doc, list)[para];
    let pos = 0;
    for (const it of p.items) {
      if (pos === off && !('t' in it) && it.kind === 'bookmark' && REF_NAME.test(it.name || '')) return it.name;
      pos += M.itemLen(it);
    }
    return '';
  };
  if (kind === 'bookmark') {
    for (const b of bookmarksOf(doc)) if (!b.name.startsWith('_')) out.push({ label: b.name, where: b.pos, name: b.name });
  } else if (kind === 'heading') {
    for (const x of headingsOf(editor)) {
      const where = { list: x.list, para: x.para, off: M.canonical(x.p, 0) };
      out.push({ label: `${'  '.repeat(x.level - 1)}${x.number ? `${x.number} ` : ''}${x.text}`.slice(0, 120), where, name: refAt(where.list, where.para, where.off) });
    }
  } else if (kind === 'footnote' || kind === 'endnote') {
    for (const [list, info] of M.indexOf(doc).lists) {
      if (info.zone !== 'body') continue;
      info.paragraphs.forEach((p, para) => {
        let off = 0;
        for (const it of p.items) {
          if (!('t' in it) && it.kind === kind) {
            const text = it.lists?.[0] ? it.lists[0].paragraphs.map(q => plainText(q, env)).join(' ') : '';
            const at = { list, para, off };
            out.push({ label: `${env.labels.get(it.c) || ''} ${text}`.trim().slice(0, 120), where: at, name: refAt(list, para, off - 1) || refAt(list, para, off) });
          }
          off += M.itemLen(it);
        }
      });
    }
  } else {
    for (const [list, info] of M.indexOf(doc).lists) {
      if (info.zone !== 'body') continue;
      info.paragraphs.forEach((p, para) => {
        for (const it of p.items) {
          if ('t' in it || it.kind !== kind || !it.caption || !it.lists?.[it.caption.list]) continue;
          const cp = it.lists[it.caption.list].paragraphs[0];
          const text = cp ? plainText(cp, env) : '';
          const where = { list: `${it.c}:${it.caption.list}`, para: 0, off: cp ? M.canonical(cp, 0) : 0 };
          if (text) out.push({ label: text.slice(0, 120), where, name: refAt(where.list, 0, where.off) });
        }
        void para;
      });
    }
  }
  return out;
}

// The document with a hidden `_Ref` bookmark at `target.where` (when it has none). -> {doc, name}.
function withRefBookmark(doc, target, kind, wanted = '') {
  if (target.name) return { doc, name: target.name };
  const name = wanted || `_Ref${String(nextRefNumber(doc)).padStart(6, '0')}`;
  const tmp = M.newTmp();
  const { list, para } = target.where;
  let { off } = target.where;
  const p = M.paragraphsOf(doc, list)[para];
  if (kind === 'footnote' || kind === 'endnote') off = Math.max(off, 0); // right before the note's mark
  const bm = { tmp, c: `~${tmp}`, cs: M.shapeAt(p, off), kind: 'bookmark', name };
  return { doc: M.withPara(doc, list, para, M.replaceInPara(p, off, off, [bm])), name };
}

// ------------------------------------------------------------------- editor --

const methods = {
  // A cross reference to `target` ({kind, target (a targetsOf entry), show}) at the caret; or, with `c`, the cross
  // reference field `c` changed. Returns an error message or null.
  applyCrossRef({ kind, target, show, c = null }) {
    if (!SHOW.some(s => s[0] === show) || !KINDS.some(k => k[0] === kind)) return '참조할 내용을 고르세요.';
    if (!target) return '참조 대상을 고르세요.';
    const name = target.name || `_Ref${String(nextRefNumber(this.doc)).padStart(6, '0')}`;
    const command = buildCommand({ kind, target: name, show });
    if (c) {
      const doc = withRefBookmark(this.doc, target, kind, name).doc;
      const loc = M.indexOf(doc).ctrls.get(c);
      if (!loc) return '필드를 찾을 수 없습니다.';
      const p = M.paragraphsOf(doc, loc.list)[loc.para];
      const items = p.items.slice();
      items[loc.item] = { ...items[loc.item], command };
      this.commit(M.withPara(doc, loc.list, loc.para, { ...p, items }), this.sel);
      return null;
    }
    // a new field at the caret, and the hidden bookmark it needs (when the target has none): one undo step
    const { doc: base, pos } = this.withoutSelection();
    const cs = this.typingShape(base, pos);
    const tb = M.newTmp();
    const te = M.newTmp();
    const items = [{ tmp: tb, c: `~${tb}`, cs, kind: 'fieldBegin', fieldType: 'CROSSREF', command, name: '' },
      { t: '…', cs }, { tmp: te, c: `~${te}`, cs, kind: 'fieldEnd', begin: tb }];
    const r = M.insertChunks(base, pos, [items]);
    let next = r.doc;
    if (!target.name) {
      const w = target.where;
      const shifted = w.list === pos.list && w.para === pos.para && w.off >= pos.off ? { ...w, off: w.off + 3 } : w;
      next = withRefBookmark(r.doc, { ...target, where: shifted }, kind, name).doc;
    }
    this.commit(next, { anchor: r.pos, focus: r.pos });
    return null;
  },

  // Go to what the cross reference `begin` points at. Returns an error message or null.
  gotoCrossRef(begin) {
    const ref = parseCommand(begin.command);
    if (!ref) return '상호 참조가 아닙니다.';
    const bm = bookmarksOf(this.doc).find(b => b.name === ref.target);
    if (!bm) return '참조 대상을 찾을 수 없습니다.';
    this.setSel(bm.pos);
    return null;
  },

  xrefContext() {
    const f = this.computedFieldAt(['CROSSREF']);
    const ui = this.xrefUi;
    if (!f || !ui) return [];
    return [
      { id: 'xref-go', label: '참조 대상으로 이동', run: () => ui.go(f.begin) },
      { id: 'xref-edit', label: '상호 참조 고치기…', run: () => ui.dialog() },
      { id: 'xref-unlink', label: '필드 풀기(글만 남김)', run: () => this.unlinkComputedField() },
    ];
  },
};

export function installXref(Editor) {
  Object.assign(Editor.prototype, methods);
  const context = Editor.prototype.marksContext;
  Editor.prototype.marksContext = function marksContext() {
    return [...context.call(this), ...this.xrefContext()];
  };
}

// ----------------------------------------------------------------------- UI --

export function setupXrefUi({ editor, toast }) {
  const go = begin => {
    const msg = editor.gotoCrossRef(begin);
    if (msg) toast(msg, 'error');
  };
  const dialog = () => {
    const field = editor.computedFieldAt(['CROSSREF']);
    const cur = field ? parseCommand(field.begin.command) : null;
    const kindSel = h('select', { id: 'xr-kind' }, ...KINDS.map(([v, t]) => h('option', { value: v, text: t })));
    const list = h('select', { id: 'xr-list', size: '9', class: 'bm-list' });
    const showSel = h('select', { id: 'xr-show' }, ...SHOW.map(([v, t]) => h('option', { value: v, text: t })));
    const info = h('div', { class: 'info', id: 'xr-info' });
    let targets = [];
    const fill = (select = '') => {
      targets = targetsOf(editor, kindSel.value);
      list.replaceChildren(...targets.map((x, i) => h('option', { value: String(i), text: x.label || '(내용 없음)' })));
      const at = select ? targets.findIndex(x => x.name === select) : -1;
      if (targets.length) list.value = String(Math.max(at, 0));
      info.textContent = targets.length ? '' : kindSel.value === 'bookmark' ? '책갈피가 없습니다. 먼저 책갈피를 넣으세요.'
        : kindSel.value === 'heading' ? '개요 수준이나 개요 스타일을 쓴 제목이 없습니다.'
          : kindSel.value === 'footnote' || kindSel.value === 'endnote' ? '그런 주석이 없습니다.' : '캡션이 달린 개체가 없습니다.';
    };
    if (cur) { kindSel.value = cur.kind; showSel.value = cur.show; }
    kindSel.addEventListener('change', () => fill());
    fill(cur?.target || '');
    openDialog(editor, {
      id: 'xref-dialog', title: field ? '상호 참조 고치기' : '상호 참조', okLabel: field ? '고치기' : '넣기',
      rows: [row('참조 대상', kindSel), h('div', { class: 'row list' }, h('span', { class: 'lbl', text: '목록' }), list), row('표시할 내용', showSel), info],
      onApply: () => {
        const target = targets[Number(list.value)];
        return editor.applyCrossRef({ kind: kindSel.value, target, show: showSel.value, c: field?.begin.c || null });
      },
    });
    list.addEventListener('dblclick', () => document.getElementById('xref-dialog-ok')?.click());
  };

  const modKey = e => (/Mac|iPhone|iPad/.test(navigator.platform || '') ? e.metaKey : e.ctrlKey);
  editor.pagesEl.addEventListener('mousedown', e => {
    if (e.button !== 0 || !modKey(e)) return;
    const hit = editor.computedAtPoint(e.clientX, e.clientY, ['CROSSREF']);
    if (!hit) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    go(hit.begin);
  }, true);

  editor.xrefUi = { dialog, go };
  return editor.xrefUi;
}
