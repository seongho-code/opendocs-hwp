// Editing conveniences of 한글 that need no file support of their own (the ones that store something are in
// dropcap.js and autocorrect.js):
//
//   모양 복사 (Alt+C)            copy the character / paragraph shape at the caret, apply it to a selection or cell block
//   글자 바꾸기                   upper / lower / title case, full-width <-> half-width (textconv.js)
//   조판 부호 지우기              delete the chosen kinds of controls in the selection, one undo step
//   골라 붙이기 (Ctrl+Alt+V)      paste as the source looks / as plain text / in the shape at the caret; HTML is understood
//
// Everything goes through the editor's ordinary edit path (`commit`, `derive`, `formatCharsIn`): a shape that is not in
// the document yet is appended to the shape tables, which is what saving writes as new definitions.

import * as M from './model.js';
import { h, row, open as openDialog } from './dlgkit.js';
import { CONVERSIONS } from './textconv.js';
import { parseHtml } from './htmlpaste.js';
import { LINK_COLOR } from './marks.js';
import { openDropCapDialog } from './dropcap.js';
import { openAutoCorrectDialog } from './autocorrect.js';
import { COPYABLE, formNamesOf, hasControls, makeCloner, parseClip, placementProblem, shapesExist } from './clone.js';
import { bookmarkNames, flowIn } from './insertfile.js';

const MARKS = new Set(['fieldBegin', 'fieldEnd', 'bookmark', 'indexMark']);
// The server's paragraphs as the editor holds new ones (`c: "~<tmp>"`).
const markNew = p => ({ ...p, items: p.items.map(it => ('t' in it ? it
  : { ...it, c: `~${it.tmp}`, ...(it.lists ? { lists: it.lists.map(l => ({ ...l, paragraphs: l.paragraphs.map(markNew) })) } : {}) })) });

const okShape = (table, id) => id != null && !!table[id] && !table[id].gap;

const radios = (name, options, value) => {
  const box = h('span', { class: 'checks', role: 'radiogroup' });
  for (const [v, label, id] of options) {
    box.append(h('label', { class: 'inline' }, h('input', { type: 'radio', name, value: v, id: id || `${name}-${v}`, checked: v === value }), ` ${label}`));
  }
  return box;
};
const checked = (dlg, name) => dlg.querySelector(`input[name="${name}"]:checked`)?.value;

// ------------------------------------------------------------------ methods --

const methods = {
  // ------------------------------------------------------------ 모양 복사 --

  // Take the shapes at the caret: {char, para, style} choose what is kept. Returns an error message or null.
  copyShapeFromCaret({ char = true, para = true, style = false } = {}) {
    if (!char && !para && !style) return '복사할 모양을 고르세요.';
    const pos = this.strip(this.sel.focus);
    const p = M.paraAt(this.doc, pos);
    if (!p) return '복사할 위치가 없습니다.';
    this.shapeClip = {
      cs: char ? this.typingShape(this.doc, pos) : null,
      ps: para ? p.ps : null,
      st: style ? p.st : null,
    };
    return null;
  },

  hasShapeClip() { return !!this.shapeClip; },

  // Apply the copied shapes to the selection or the cell block. Returns an error message or null.
  applyShapeClip() {
    if (this.readOnly) return '읽기 전용 문서는 고칠 수 없습니다.';
    const clip = this.shapeClip;
    if (!clip) return '먼저 선택 없이 Alt+C로 복사할 모양을 고르세요.';
    const doc0 = this.doc;
    if (clip.cs !== null && !okShape(doc0.charShapes, clip.cs)) return '복사한 글자 모양을 찾을 수 없습니다.';
    if (clip.ps !== null && !okShape(doc0.paraShapes, clip.ps)) return '복사한 문단 모양을 찾을 수 없습니다.';
    let doc = doc0;
    for (const { s, e } of this.formatTargets()) {
      if (clip.cs !== null) doc = this.formatCharsIn(doc, s, e, () => clip.cs);
      if (clip.ps !== null || clip.st !== null) {
        const paras = M.paragraphsOf(doc, s.list).slice();
        let changed = false;
        for (let pi = s.para; pi <= e.para; pi++) {
          const p = paras[pi];
          const np = { ...p, ...(clip.ps !== null ? { ps: clip.ps } : {}), ...(clip.st !== null ? { st: clip.st } : {}) };
          if (np.ps !== p.ps || np.st !== p.st) { paras[pi] = np; changed = true; }
        }
        if (changed) doc = M.withList(doc, s.list, paras);
      }
    }
    if (doc !== doc0) this.commitKeepBlock(doc);
    return null;
  },

  // ------------------------------------------------------------ 글자 바꾸기 --

  // Convert the selected text with CONVERSIONS[kind]; the character shapes stay. Returns an error message or null.
  convertText(kind) {
    if (this.readOnly) return '읽기 전용 문서는 고칠 수 없습니다.';
    const conv = CONVERSIONS[kind]?.[1];
    if (!conv) return '알 수 없는 변환입니다.';
    if (!this.cellSel && M.collapsed(this.sel)) return '바꿀 글을 먼저 선택하세요.';
    let doc = this.doc;
    let delta = 0;
    for (const { s, e } of this.formatTargets()) {
      const paras = M.paragraphsOf(doc, s.list).slice();
      let changed = false;
      for (let pi = s.para; pi <= e.para; pi++) {
        const p = paras[pi];
        const len = M.paraLen(p);
        const a = pi === s.para ? s.off : 0;
        const b = pi === e.para ? e.off : len;
        const items = [];
        let pos = 0;
        for (const it of p.items) {
          const n = M.itemLen(it);
          const st = pos;
          pos += n;
          const lo = Math.max(a, st);
          const hi = Math.min(b, pos);
          if (!('t' in it) || hi <= lo) { items.push(it); continue; }
          const mid = it.t.slice(lo - st, hi - st);
          const out = conv(mid);
          if (out === mid) { items.push(it); continue; }
          if (lo > st) items.push({ t: it.t.slice(0, lo - st), cs: it.cs });
          items.push({ t: out, cs: it.cs });
          if (hi < pos) items.push({ t: it.t.slice(hi - st), cs: it.cs });
          if (pi === e.para) delta += out.length - mid.length;
        }
        const next = { ...p, items: M.mergeItems(items) };
        if (next.items.length !== p.items.length || next.items.some((it, i) => it !== p.items[i] && (it.t !== p.items[i].t || it.cs !== p.items[i].cs))) {
          paras[pi] = next;
          changed = true;
        }
      }
      if (changed) doc = M.withList(doc, s.list, paras);
    }
    if (doc === this.doc) return null;
    let sel = this.sel;
    if (!this.cellSel && delta) {
      const [s, e] = M.orderedSel(this.sel);
      const end = { ...e, off: e.off + delta };
      sel = M.comparePos(this.sel.anchor, this.sel.focus) <= 0 ? { anchor: this.sel.anchor, focus: end } : { anchor: end, focus: s };
    }
    this.commitKeepBlock2(doc, sel);
    return null;
  },

  // commitKeepBlock with a given selection
  commitKeepBlock2(doc, sel) {
    const block = this.cellSel;
    this.commit(doc, sel);
    if (block) {
      this.cellSel = block;
      this.paintSelection();
    }
  },

  // ------------------------------------------------------ 조판 부호 지우기 --

  // The ranges the control clearing works on: the cell block's cells, the selection, or the whole list of the caret.
  clearScope() {
    if (this.cellSel) return { label: '셀 블록', targets: this.formatTargets() };
    if (!M.collapsed(this.sel)) {
      const [s, e] = M.orderedSel(this.sel);
      return { label: '선택한 부분', targets: [{ list: s.list, s: this.strip(s), e: this.strip(e) }] };
    }
    const list = this.sel.focus.list;
    const paras = M.paragraphsOf(this.doc, list);
    const last = paras[paras.length - 1];
    return { label: '현재 목록 전체', targets: [{ list, s: { list, para: 0, off: 0 }, e: { list, para: paras.length - 1, off: M.paraLen(last) } }] };
  },

  // {counts: {category: n}, plan: Map(list -> Map(para -> {drop: Set(item index), unlink: [from, to][]}))} for the
  // categories in `want` (null: count all).
  scanControls(want = null) {
    const counts = {};
    const plan = [];
    for (const { s, e } of this.clearScope().targets) {
      const paras = M.paragraphsOf(this.doc, s.list);
      for (let pi = s.para; pi <= e.para; pi++) {
        const p = paras[pi];
        const a = pi === s.para ? s.off : 0;
        const b = pi === e.para ? e.off : M.paraLen(p);
        const offs = [];
        let pos = 0;
        for (const it of p.items) { offs.push(pos); pos += M.itemLen(it); }
        const inside = i => offs[i] >= a && offs[i] < b;
        const spans = M.fieldSpans(p);
        const drop = new Set();
        const unlink = [];
        p.items.forEach((it, i) => {
          if ('t' in it || !inside(i)) return;
          let cat = CATEGORY_OF[it.kind] || null;
          if (it.kind === 'fieldBegin') {
            const span = spans.find(sp => sp.bi === i);
            if (!span || !inside(span.ei)) return; // a field that is not wholly inside is left alone
            cat = FIELD_CATEGORY[it.fieldType] || 'field';
            counts[cat] = (counts[cat] || 0) + 1;
            if (want && !want.has(cat)) return;
            drop.add(i);
            drop.add(span.ei);
            if (cat === 'link') unlink.push([span.bi, span.ei, it.cs]);
            else if (cat === 'click' && it.dirty === false) for (let k = span.bi + 1; k < span.ei; k++) drop.add(k); // the guide text
            return;
          }
          if (it.kind === 'fieldEnd' || !cat) return;
          counts[cat] = (counts[cat] || 0) + 1;
          if (!want || want.has(cat)) drop.add(i);
        });
        if (drop.size) plan.push({ list: s.list, para: pi, drop, unlink });
      }
    }
    return { counts, plan };
  },

  // Delete the controls of the categories in `kinds` (an array of category names) as one edit.
  // Returns an error message or null.
  clearControls(kinds) {
    if (this.readOnly) return '읽기 전용 문서는 고칠 수 없습니다.';
    const want = new Set(kinds);
    if (!want.size) return '지울 조판 부호를 고르세요.';
    const { plan } = this.scanControls(want);
    if (!plan.length) return '지울 조판 부호가 없습니다.';
    const memo = new Map();
    const unlinkShape = (cs, plain) => {
      const key = `${cs}/${plain}`;
      if (!memo.has(key)) {
        const sh = this.env.cs(cs);
        const base = this.env.cs(plain);
        memo.set(key, sh.color === LINK_COLOR || sh.underlineColor === LINK_COLOR
          ? this.derive(this.doc.charShapes, cs, { color: base.color, underline: base.underline, underlineColor: base.underlineColor }) : cs);
      }
      return memo.get(key);
    };
    let doc = this.doc;
    for (const { list, para, drop, unlink } of plan) {
      const p = M.paragraphsOf(doc, list)[para];
      const items = [];
      p.items.forEach((it, i) => {
        if (drop.has(i)) return;
        const link = unlink.find(([bi, ei]) => i > bi && i < ei);
        items.push(link && 't' in it ? { t: it.t, cs: unlinkShape(it.cs, link[2]) } : it);
      });
      doc = M.withPara(doc, list, para, { ...p, items: M.mergeItems(items) });
    }
    const start = this.clearScope().targets[0].s;
    this.cellSel = null;
    this.commit(doc, { anchor: { ...start }, focus: { ...start } });
    return null;
  },

  // ------------------------------------------------------------ 붙여넣기 --

  // Paste what the clipboard holds: {html, text, raw} (raw: this editor's own JSON) in `mode`:
  //   'keep' the source's own shapes (the editor's own copy, HTML, else plain text)
  //   'text' plain text only, in the shape at the caret
  //   'fit'  the source's structure (paragraphs, tables, objects) in the shape at the caret
  pasteSource(src, mode = 'keep') {
    if (this.readOnly) return false;
    this.expandUntouched();
    const own = parseClip(src.raw);
    const chunks = own?.chunks;
    if (mode === 'text') {
      const text = src.text || (chunks ? chunks.map(items => items.map(it => ('t' in it ? it.t : '')).join('')).join('\n') : '');
      if (!text) return false;
      this.insertText(text);
      return true;
    }
    // this very document (not the same file opened again, nor another tab)
    if (chunks && own.doc === this.docId && own.origin === (this.origin ?? null) && shapesExist(this.doc, own)) {
      return this.pasteOwn(own, mode);
    }
    if (own?.clip && this.fetchClip) {
      this.pasteForeign(own, src, mode);
      return true;
    }
    return this.pasteOutside(src, mode);
  },

  // HTML or plain text.
  pasteOutside(src, mode) {
    if (src.html && this.pasteHtml(src.html, mode)) return true;
    if (src.text) {
      this.insertText(src.text);
      return true;
    }
    return false;
  },

  // Where a paste goes. An object that is selected stays: what is pasted goes behind it (that is how a copy of the
  // selected object is made with Ctrl+C, Ctrl+V).
  pasteBase(own) {
    if (own.chunks && hasControls(own.chunks) && this.selectedPicture?.()) {
      const [, end] = M.orderedSel(this.sel);
      return { doc: this.doc, pos: this.strip(end) };
    }
    return this.withoutSelection();
  },

  // The editor's own copy, pasted into the document it was made in. Text is inserted as it is. A control that is no
  // longer in the document after a cut keeps its identity (it moves); any other one is copied (js/clone.js).
  pasteOwn(own, mode) {
    let base = this.pasteBase(own);
    // an object that was cut while recording is still where it was, inside its deletion: pasting it moves it
    if (own.cut) base = this.takeDeleted(base, own.chunks);
    const { doc, pos } = base;
    const present = M.controlKeys(doc);
    const cloner = makeCloner({ keyOfTmp: this.keyOfTmp, formNames: formNamesOf(doc) });
    let lost = 0;
    let chunks = own.chunks.map(items => items.flatMap(it => {
      if ('t' in it) return [it];
      const here = present.has(it.c);
      if (!here && (own.cut || MARKS.has(it.kind))) return [it];
      if (MARKS.has(it.kind)) return []; // (fields and bookmarks stay where they are)
      if (COPYABLE.has(it.kind)) return [cloner.item(it)];
      lost += 1;
      return [];
    }));
    cloner.finish();
    let shapes = own.paraShapes;
    if (mode === 'fit') ({ chunks, shapes } = this.fitShapes(doc, pos, chunks));
    const problem = placementProblem(doc, pos.list, chunks.flat());
    if (problem) { this.onNotice?.(problem); return true; }
    const r = M.insertChunks(doc, pos, chunks, shapes);
    this.commit(r.doc, { anchor: r.pos, focus: r.pos });
    if (lost) this.onNotice?.(`복사할 수 없는 컨트롤 ${lost}개는 붙이지 않았습니다.`);
    return true;
  },

  fitShapes(doc, pos, chunks) {
    const cs = this.typingShape(doc, pos);
    const p = M.paraAt(doc, pos);
    return {
      chunks: chunks.map(items => items.map(it => ('t' in it ? { t: it.t, cs } : it))),
      shapes: chunks.map(() => ({ ps: p.ps, st: p.st })),
    };
  },

  // A copy made in another document (or before this one was opened again): the server has it under its name and gives
  // it back in this document's shapes and styles (app/clip.py). One undo step, when the answer comes.
  async pasteForeign(own, src, mode) {
    const docId = this.docId;
    const p = M.paraAt(this.doc, this.sel.focus);
    const at = { cs: M.shapeAt(p, this.sel.focus.off), ps: p.ps, st: p.st };
    let payload;
    try {
      payload = await this.fetchClip(own.clip, at, bookmarkNames(this.doc));
    } catch (err) {
      if (this.docId !== docId) return;
      this.onNotice?.(own.chunks && hasControls(own.chunks) ? `${err.message} 글만 붙였습니다.` : err.message);
      this.pasteOutside(src, mode);
      return;
    }
    if (this.docId !== docId || this.readOnly) return; // (another tab was chosen meanwhile)
    const base = this.pasteBase(own);
    const { pos } = base;
    const defs = Object.fromEntries(Object.entries(payload.defs).filter(([, v]) => v !== undefined));
    const doc = { ...base.doc, ...defs };
    const cloner = makeCloner({ formNames: formNamesOf(doc), foreign: true, keepMarks: true });
    let paras = cloner.paragraphs(payload.sections.flatMap(s => s.paragraphs).map(markNew), { nested: false });
    cloner.finish();
    if (mode === 'fit') {
      const fit = this.fitShapes(doc, pos, paras.map(x => x.items));
      paras = paras.map((x, i) => ({ ...x, ...fit.shapes[i], items: fit.chunks[i] }));
    }
    const problem = placementProblem(doc, pos.list, paras.flatMap(x => x.items));
    if (problem) { this.onNotice?.(problem); return; }
    if (!paras.length) return;
    const r = flowIn(doc, pos, paras);
    this.commit(r.doc, { anchor: r.pos, focus: r.pos });
    const dropped = payload.dropped || [];
    if (dropped.length) {
      this.onNotice?.(`다른 문서에서 붙이며 달라진 것: ${dropped.map(d => `${d.what} ${d.count}개(${d.why})`).join(', ')}`);
    }
  },

  // HTML as paragraphs of styled runs and tables. False when it holds nothing the plain text would not give.
  pasteHtml(html, mode = 'keep') {
    const { doc, pos } = this.withoutSelection();
    const base = this.typingShape(doc, pos);
    const baseSize = this.env.cs(base).size / 100;
    let parsed;
    try { parsed = parseHtml(html, { baseSize }); } catch (err) { console.warn('paste html', err); return false; }
    if (!parsed.blocks.length || !parsed.styled) return false;
    const p = M.paraAt(doc, pos);
    const fit = mode === 'fit';
    const csMemo = new Map();
    const csFor = st => {
      if (fit) return base;
      const key = JSON.stringify(st);
      if (csMemo.has(key)) return csMemo.get(key);
      const ch = {};
      if (st.bold !== undefined) ch.bold = st.bold;
      if (st.italic !== undefined) ch.italic = st.italic;
      if (st.underline !== undefined) ch.underline = st.underline ? 'BOTTOM' : 'NONE';
      if (st.strike !== undefined) ch.strike = st.strike;
      if (st.sup) Object.assign(ch, { sup: true, sub: false });
      else if (st.sub) Object.assign(ch, { sub: true, sup: false });
      if (st.size) ch.size = Math.min(409600, Math.max(100, Math.round(st.size * 100)));
      if (st.color) ch.color = st.color.toUpperCase();
      if (st.shade) ch.shade = st.shade.toUpperCase();
      if (st.face) ch.faces = Array(7).fill(st.face);
      const id = this.derive(doc.charShapes, base, ch);
      csMemo.set(key, id);
      return id;
    };
    const psFor = align => {
      if (fit || !align || this.env.ps(p.ps).align === align) return p.ps;
      return this.derive(doc.paraShapes, p.ps, { align });
    };
    const inBody = /^s\d+$/.test(pos.list);
    const itemsOf = runs => M.mergeItems(runs.map(r => ({ t: r.t, cs: csFor(r.st) })));
    const chunks = [];
    const shapes = [];
    for (const b of parsed.blocks) {
      if (b.type === 'para') {
        chunks.push(itemsOf(b.runs));
        shapes.push({ ps: psFor(b.align), st: p.st });
      } else if (!inBody) {
        // a table inside a table cell or a text box: its rows become lines of text
        for (const r of b.rows) {
          const items = [];
          r.forEach((c, i) => { if (i) items.push({ t: '\t', cs: base }); items.push(...itemsOf(c.runs)); });
          chunks.push(M.mergeItems(items));
          shapes.push({ ps: p.ps, st: p.st });
        }
      } else {
        const table = this.tableFromRows(doc, pos, b.rows.map(r => r.map(c => itemsOf(c.runs))));
        if (!chunks.length) { chunks.push([]); shapes.push({ ps: p.ps, st: p.st }); }
        chunks.push([table]);
        shapes.push({ ps: p.ps, st: p.st });
      }
    }
    if (!chunks.length) return false;
    if (chunks[chunks.length - 1].some(it => it.kind === 'table')) { chunks.push([]); shapes.push({ ps: p.ps, st: p.st }); }
    const r = M.insertChunks(doc, pos, chunks, shapes);
    this.commit(r.doc, { anchor: r.pos, focus: r.pos });
    return true;
  },
};

// control kind -> clearing category
const CATEGORY_OF = {
  table: 'table', picture: 'picture', shape: 'shape', equation: 'equation', ole: 'ole', form: 'form', footnote: 'note',
  endnote: 'note', dutmal: 'dutmal', compose: 'compose', bookmark: 'bookmark', comment: 'comment', indexMark: 'indexMark',
};
const FIELD_CATEGORY = { CLICK_HERE: 'click', HYPERLINK: 'link', MEMO: 'memo' };
export const CATEGORIES = [
  ['table', '표'], ['picture', '그림'], ['shape', '도형 (글상자 포함)'], ['equation', '수식'], ['ole', 'OLE 개체·차트'],
  ['form', '양식 개체'], ['note', '각주/미주'], ['click', '누름틀 (쓴 글은 남김)'], ['link', '하이퍼링크 (글은 남김)'],
  ['bookmark', '책갈피'], ['comment', '숨은 설명'], ['memo', '메모'], ['dutmal', '덧말'], ['compose', '글자 겹침'],
  ['indexMark', '찾아보기 표식'], ['field', '그 밖의 필드 (글은 남김)'],
];

// ---------------------------------------------------------------- the editor --

export function installEditConv(Editor) {
  const proto = Editor.prototype;
  Object.assign(proto, methods);

  // Alt+C (모양 복사), Ctrl+Alt+V (골라 붙이기)
  const marksKey = proto.marksKey;
  proto.marksKey = function (e) {
    const ui = this.convUi;
    if (ui && !e.shiftKey && e.altKey) {
      if (!e.ctrlKey && !e.metaKey && e.code === 'KeyC') { e.preventDefault(); ui.copyShape(); return true; }
      if ((e.ctrlKey || e.metaKey) && e.code === 'KeyV') { e.preventDefault(); ui.pasteSpecial(); return true; }
    }
    return marksKey.call(this, e);
  };
}

// ----------------------------------------------------------------- dialogs --

export function setupConvUi({ editor, toast }) {
  const say = r => { if (r) toast(r, 'error'); return r; };

  const ui = {
    dropCap: () => openDropCapDialog(editor, toast),
    autoCorrect: () => openAutoCorrectDialog(editor, toast),

    // Alt+C: no selection -> choose what to copy; a selection (or cell block) -> apply it
    copyShape() {
      if (editor.cellSel || !M.collapsed(editor.sel)) {
        if (!editor.hasShapeClip()) { toast('먼저 선택 없이 Alt+C로 복사할 모양을 고르세요.', 'error'); return null; }
        if (!say(editor.applyShapeClip())) toast('모양을 적용했습니다.');
        return null;
      }
      const mode = radios('sc-mode', [['char', '글자 모양'], ['para', '문단 모양'], ['both', '글자 모양과 문단 모양 둘 다']], 'both');
      const style = h('input', { type: 'checkbox', id: 'sc-style' });
      return openDialog(editor, {
        id: 'shapecopy-dialog', title: '모양 복사', okLabel: '복사',
        rows: [row('복사할 모양', mode), row('스타일', h('label', { class: 'inline' }, style, ' 글자 스타일·문단 스타일도 복사'))],
        extra: h('div', { class: 'info', text: '복사한 뒤 글을 블록(또는 셀 블록)으로 잡고 Alt+C를 다시 누르면 적용합니다.' }),
        onApply: dlg => {
          const m = checked(dlg, 'sc-mode');
          const bad = editor.copyShapeFromCaret({ char: m !== 'para', para: m !== 'char', style: style.checked });
          if (!bad) toast('모양을 복사했습니다. 적용할 곳을 블록으로 잡고 Alt+C를 누르세요.');
          return bad;
        },
      });
    },

    changeCase() {
      if (!editor.cellSel && M.collapsed(editor.sel)) { toast('바꿀 글을 먼저 선택하세요.', 'error'); return null; }
      const kinds = [['upper', '대문자로'], ['lower', '소문자로'], ['title', '단어의 첫 글자만 대문자로'], ['full', '전각으로'], ['half', '반각으로']];
      return openDialog(editor, {
        id: 'changecase-dialog', title: '글자 바꾸기', okLabel: '바꾸기',
        rows: [row('영문', radios('cc-kind', kinds.slice(0, 3).map(([v, l]) => [v, l, `cc-${v}`]), 'upper')),
          row('너비', radios('cc-kind', kinds.slice(3).map(([v, l]) => [v, l, `cc-${v}`]), ''))],
        extra: h('div', { class: 'info', text: '글자 모양은 그대로 둡니다. 한글 ↔ 한자 바꾸기는 편집 > 한자로 바꾸기(F9)입니다.' }),
        onApply: dlg => editor.convertText(checked(dlg, 'cc-kind') || 'upper'),
      });
    },

    clearControls() {
      const { counts } = editor.scanControls();
      const scope = editor.clearScope().label;
      const total = Object.values(counts).reduce((a, b) => a + b, 0);
      if (!total) { toast(`${scope}에 지울 조판 부호가 없습니다.`, 'error'); return null; }
      const boxes = CATEGORIES.map(([key, label]) => {
        const n = counts[key] || 0;
        const input = h('input', { type: 'checkbox', id: `cc-ctl-${key}`, value: key, checked: n > 0, disabled: n === 0 });
        return h('label', { class: 'inline ctl-row' }, input, ` ${label} `, h('span', { class: 'ctl-count', text: `(${n})` }));
      });
      return openDialog(editor, {
        id: 'clearctrl-dialog', title: '조판 부호 지우기', okLabel: '지우기',
        rows: [row('범위', h('span', { id: 'cc-scope', text: scope })), h('div', { class: 'ctl-list' }, ...boxes)],
        extra: h('div', { class: 'info', text: '고른 종류를 한 번의 편집으로 지웁니다(되돌리기 한 번). 하이퍼링크·누름틀·필드는 안의 글을 남깁니다.' }),
        onApply: dlg => editor.clearControls([...dlg.querySelectorAll('.ctl-list input:checked')].map(i => i.value)),
      });
    },

    async pasteSpecial() {
      let src = null;
      const info = h('div', { class: 'info', id: 'ps-info', text: '클립보드를 읽는 중…' });
      const dlg = openDialog(editor, {
        id: 'pastespecial-dialog', title: '골라 붙이기', okLabel: '붙이기',
        rows: [row('붙이는 방법', radios('ps-mode', [['keep', '원본 형식 유지'], ['text', '텍스트만'], ['fit', '현재 모양에 맞춤']], 'keep'))],
        extra: info,
        onApply: d => {
          if (!src) return '붙여 넣을 내용이 없습니다. 이 창에서 Ctrl+V를 눌러 내용을 보내 주세요.';
          if (!editor.pasteSource(src, checked(d, 'ps-mode') || 'keep')) return '붙여 넣을 내용이 없습니다.';
          return null;
        },
      });
      const describe = s => {
        const kinds = [s.raw ? '이 편집기에서 복사한 내용' : '', s.html ? 'HTML' : '', s.text ? `글 ${s.text.length}자` : ''].filter(Boolean);
        return `클립보드: ${kinds.join(', ') || '비어 있음'}`;
      };
      const take = s => { src = s; info.textContent = describe(s); };
      dlg.addEventListener('paste', e => {
        e.preventDefault();
        const dt = e.clipboardData;
        take({ html: dt.getData('text/html'), text: dt.getData('text/plain'), raw: dt.getData('application/x-opendocs-hwp') });
      });
      try {
        const items = await Promise.race([navigator.clipboard.read(), new Promise((_, no) => setTimeout(() => no(new Error('timeout')), 1500))]);
        const got = { html: '', text: '', raw: '' };
        for (const item of items) {
          if (item.types.includes('text/html')) got.html = await (await item.getType('text/html')).text();
          if (item.types.includes('text/plain')) got.text = await (await item.getType('text/plain')).text();
        }
        const last = editor.lastCopy;
        if (last && last.text === got.text) got.raw = last.raw;
        if (!src && (got.html || got.text)) take(got);
        if (src) return dlg;
      } catch (err) { /* no permission or nothing readable: use the last copy or wait for Ctrl+V */ }
      if (!src) {
        const last = editor.lastCopy;
        if (last) take({ html: '', text: last.text, raw: last.raw });
        else info.textContent = '클립보드를 읽을 수 없습니다. 이 창에서 Ctrl+V를 눌러 붙여 넣을 내용을 보내 주세요.';
      }
      return dlg;
    },
  };
  editor.convUi = ui;
  return ui;
}
