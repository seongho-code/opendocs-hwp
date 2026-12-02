// Headers, footers, page numbers, footnotes and endnotes made in the editor (한글's 쪽 → 머리말/꼬리말,
// 쪽 번호 매기기, 입력 → 각주/미주). Installed on the Editor prototype (installFurniture); the new items
// follow the new-control protocol of app/common.py (kinds in app/furniture.py). 한글 keeps headers,
// footers and page numbers in the first paragraph of the section, after the section/column definitions;
// notes are placed at the caret.

import * as M from './model.js';
import { geometry } from './layout.js';

// Controls that lead the first paragraph of a section: new ones go after them.
const LEAD = new Set(['secd', 'cold', 'header', 'footer', 'pageNum', 'newNum', 'pageHiding', 'pageOddEven']);
const NOTE_ZONES = new Set(['header', 'footer', 'footnote', 'endnote', 'master']);
const NOTE_AREA_KINDS = new Set(['header', 'footer', 'footnote', 'endnote']);
export const PAGE_TYPES = [['BOTH', '양쪽'], ['ODD', '홀수쪽'], ['EVEN', '짝수쪽']];
export const NUMBER_POSITIONS = [
  ['NONE', '쪽 번호 없음'], ['TOP_LEFT', '왼쪽 위'], ['TOP_CENTER', '가운데 위'], ['TOP_RIGHT', '오른쪽 위'],
  ['BOTTOM_LEFT', '왼쪽 아래'], ['BOTTOM_CENTER', '가운데 아래'], ['BOTTOM_RIGHT', '오른쪽 아래'],
  ['OUTSIDE_TOP', '바깥쪽 위'], ['OUTSIDE_BOTTOM', '바깥쪽 아래'], ['INSIDE_TOP', '안쪽 위'], ['INSIDE_BOTTOM', '안쪽 아래'],
];
// Every number shape the layout can write (layout.js formatNumber); 십각형 원 (DECAGON_CIRCLE*) is kept by the
// model but drawn as plain digits, so the dialog does not offer it.
export const NUMBER_FORMATS = [
  ['DIGIT', '1 2 3'], ['CIRCLED_DIGIT', '① ② ③'], ['ROMAN_CAPITAL', 'I II III'], ['ROMAN_SMALL', 'i ii iii'],
  ['LATIN_CAPITAL', 'A B C'], ['LATIN_SMALL', 'a b c'], ['CIRCLED_LATIN_CAPITAL', 'Ⓐ Ⓑ Ⓒ'],
  ['CIRCLED_LATIN_SMALL', 'ⓐ ⓑ ⓒ'], ['HANGUL_SYLLABLE', '가 나 다'], ['CIRCLED_HANGUL_SYLLABLE', '㉮ ㉯ ㉰'],
  ['HANGUL_JAMO', 'ㄱ ㄴ ㄷ'], ['CIRCLED_HANGUL_JAMO', '㉠ ㉡ ㉢'], ['HANGUL_PHONETIC', '일 이 삼'],
  ['IDEOGRAPH', '一 二 三'], ['CIRCLED_IDEOGRAPH', '㊀ ㊁ ㊂'],
];
// The options with the current value kept even when it is not one of them.
export const withCurrent = (options, value) => (options.some(o => o[0] === value) ? options : [...options, [value, value]]);

const sectionList = sec => `s${sec}`;

function leadingEnd(p) {
  let n = 0;
  while (n < p.items.length && !('t' in p.items[n]) && LEAD.has(p.items[n].kind)) n += 1;
  return n;
}

// The first control of `kind` (and page type `apply`, for headers/footers) among the section's own paragraphs.
function findTop(doc, sec, kind, apply = null) {
  const paras = doc.sections[sec].paragraphs;
  for (let pi = 0; pi < paras.length; pi++) {
    const items = paras[pi].items;
    for (let ii = 0; ii < items.length; ii++) {
      const it = items[ii];
      if ('t' in it || it.kind !== kind) continue;
      if (apply && (it.apply || 'BOTH') !== apply) continue;
      return { pi, ii, item: it };
    }
  }
  return null;
}

// How many controls of `kind` come before `pos` in reading order (notes in notes/headers do not count).
function countBefore(doc, kind, pos) {
  let n = 0;
  let done = false;
  const visit = (list, paragraphs) => {
    for (let pi = 0; pi < paragraphs.length && !done; pi++) {
      let off = 0;
      for (const it of paragraphs[pi].items) {
        if (list === pos.list && pi === pos.para && off >= pos.off) { done = true; return; }
        if (!('t' in it)) {
          if (it.kind === kind) n += 1;
          if (it.lists && !NOTE_AREA_KINDS.has(it.kind)) it.lists.forEach((l, k) => { if (!done) visit(`${it.c}:${k}`, l.paragraphs); });
        }
        off += M.itemLen(it);
      }
      if (list === pos.list && pi === pos.para) { done = true; return; }
    }
  };
  doc.sections.forEach((s, i) => { if (!done) visit(sectionList(i), s.paragraphs); });
  return n;
}

function firstNote(doc, kind) {
  let found = null;
  const visit = paragraphs => {
    for (const p of paragraphs) {
      for (const it of p.items) {
        if (found) return;
        if ('t' in it) continue;
        if (it.kind === kind && it.lists?.[0]?.paragraphs[0]) { found = it; return; }
        if (it.lists && !NOTE_AREA_KINDS.has(it.kind)) for (const l of it.lists) visit(l.paragraphs);
      }
    }
  };
  for (const s of doc.sections) visit(s.paragraphs);
  return found;
}

const methods = {
  // The shapes of the style called `name` (or the first style).
  styleLike(name, p) {
    const doc = this.doc;
    const st = doc.styles.find(s => s.name === name) || doc.styles[0];
    const okPara = id => doc.paraShapes[id] && !doc.paraShapes[id].gap;
    const okChar = id => doc.charShapes[id] && !doc.charShapes[id].gap;
    return {
      ps: st && okPara(st.paraShape) ? st.paraShape : p.ps,
      st: st ? st.id : p.st,
      cs: st && okChar(st.charShape) ? st.charShape : p.ecs,
    };
  },

  focusSection() {
    return M.indexOf(this.doc).lists.get(this.sel.focus.list)?.sec ?? 0;
  },

  // The header/footer whose text holds the caret: {ctrl item, parent}.
  furnitureAround(pos = this.sel.focus) {
    for (const l of M.ancestry(this.doc, pos.list)) {
      if (!l.parent) continue;
      const owner = M.paragraphsOf(this.doc, l.parent.list)[l.parent.para].items[l.parent.item];
      if (owner.kind === 'header' || owner.kind === 'footer') return { item: owner, parent: l.parent };
    }
    return null;
  },

  furnitureState() {
    const sec = this.focusSection();
    const zone = M.indexOf(this.doc).lists.get(this.sel.focus.list)?.zone || 'body';
    return {
      inHeaderFooter: !!this.furnitureAround(),
      canNote: !NOTE_ZONES.has(zone),
      pageNumber: findTop(this.doc, sec, 'pageNum')?.item || null,
    };
  },

  // -------------------------------------------------- header and footer --

  // Add a header/footer for `apply` to the caret's section and put the caret in it; when the section
  // already has one for that page type the caret just moves into it. Returns 'new' or 'existing'.
  insertHeaderFooter(kind, apply = 'BOTH') {
    const sec = this.focusSection();
    const found = findTop(this.doc, sec, kind, apply);
    if (found) {
      const pos = this.firstPos(`${found.item.c}:0`);
      this.setSel(pos);
      return 'existing';
    }
    const secObj = this.doc.sections[sec];
    const g = geometry(secObj);
    const p0 = secObj.paragraphs[0];
    const at = leadingEnd(p0);
    const like = this.styleLike(kind === 'header' ? '머리말' : '꼬리말', p0);
    const tmp = M.newTmp();
    const item = {
      tmp, c: `~${tmp}`, cs: M.shapeAt(p0, at), kind, apply,
      lists: [{
        tmp: M.newTmp(), vAlign: kind === 'header' ? 'TOP' : 'BOTTOM', width: Math.round(g.body.w),
        height: secObj.page[kind === 'header' ? 'header' : 'footer'],
        paragraphs: [{ ps: like.ps, st: like.st, pageBreak: false, columnBreak: false, ecs: like.cs, items: [], tmp: M.newTmp() }],
      }],
    };
    const doc = this.putInFirstParagraph(sec, at, item);
    const pos = this.firstPos(`${item.c}:0`, doc);
    this.commit(doc, { anchor: pos, focus: pos });
    return 'new';
  },

  // The document with `item` inserted at item index `at` of the section's first paragraph.
  putInFirstParagraph(sec, at, item, doc = this.doc) {
    const p0 = doc.sections[sec].paragraphs[0];
    const items = p0.items.slice();
    items.splice(at, 0, item);
    return M.withPara(doc, sectionList(sec), 0, { ...p0, items });
  },

  // Delete the header/footer the caret is in; the caret goes to the text it belonged to.
  removeHeaderFooter() {
    const around = this.furnitureAround();
    if (!around) return false;
    const { parent } = around;
    const p = M.paragraphsOf(this.doc, parent.list)[parent.para];
    const off = M.offsetOfItem(p, parent.item);
    const np = { ...p, items: p.items.filter((_, i) => i !== parent.item) };
    const doc = M.withPara(this.doc, parent.list, parent.para, np);
    const pos = { list: parent.list, para: parent.para, off: Math.min(off, M.paraLen(np)) };
    this.commit(doc, { anchor: pos, focus: pos });
    return true;
  },

  // ---------------------------------------------------------- page number --

  // Number the pages of the caret's section ({pos, format, sideChar}); `pos: 'NONE'` removes the numbering.
  // An existing page number control is replaced where it is.
  setPageNumber({ pos, format = 'DIGIT', sideChar = '' }) {
    const sec = this.focusSection();
    const found = findTop(this.doc, sec, 'pageNum');
    if (pos === 'NONE') return this.removePageNumber();
    const tmp = M.newTmp();
    const secObj = this.doc.sections[sec];
    const list = sectionList(sec);
    let doc;
    let sel = this.sel;
    const shift = (s, p, at, d) => (s.list === list && s.para === p && s.off >= at ? { ...s, off: s.off + d } : s);
    if (found) {
      const p = secObj.paragraphs[found.pi];
      const item = { tmp, c: `~${tmp}`, cs: found.item.cs, kind: 'pageNum', pos, format, sideChar, prefix: '', suffix: '' };
      const items = p.items.slice();
      items[found.ii] = item;
      doc = M.withPara(this.doc, list, found.pi, { ...p, items });
    } else {
      const p0 = secObj.paragraphs[0];
      const at = leadingEnd(p0);
      const item = { tmp, c: `~${tmp}`, cs: M.shapeAt(p0, at), kind: 'pageNum', pos, format, sideChar, prefix: '', suffix: '' };
      doc = this.putInFirstParagraph(sec, at, item);
      sel = { anchor: shift(sel.anchor, 0, at, 1), focus: shift(sel.focus, 0, at, 1) };
    }
    this.commit(doc, sel);
    return true;
  },

  // 구역의 시작 쪽 번호 (`sections[k].pageStart`): the number the first page of section `si` gets; 0 continues the
  // numbering of the section before. Returns false when nothing changes.
  setPageStart(si, n) {
    const sec = this.doc.sections[si];
    if (!sec || (sec.pageStart || 0) === n) return false;
    const sections = this.doc.sections.map((s, i) => (i === si ? { ...s, pageStart: n } : s));
    this.commit({ ...this.doc, sections }, this.sel);
    return true;
  },

  removePageNumber() {
    const sec = this.focusSection();
    const list = sectionList(sec);
    let doc = this.doc;
    let sel = this.sel;
    let any = false;
    doc.sections[sec].paragraphs.forEach((p, pi) => {
      const idx = [];
      p.items.forEach((it, i) => { if (!('t' in it) && it.kind === 'pageNum') idx.push(i); });
      if (!idx.length) return;
      any = true;
      const cur = M.paragraphsOf(doc, list)[pi];
      const offs = idx.map(i => M.offsetOfItem(cur, i));
      doc = M.withPara(doc, list, pi, { ...cur, items: cur.items.filter((it, i) => !idx.includes(i)) });
      const fix = s => (s.list === list && s.para === pi ? { ...s, off: s.off - offs.filter(o => o < s.off).length } : s);
      sel = { anchor: fix(sel.anchor), focus: fix(sel.focus) };
    });
    if (!any) return false;
    this.commit(doc, sel);
    return true;
  },

  // ----------------------------------------------------------------- notes --

  // Insert a footnote/endnote mark at the caret and put the caret in the note's text. The number follows
  // the notes before the caret; the shapes follow the notes the document already has (else the 각주/미주 styles).
  insertNote(kind) {
    const zone = M.indexOf(this.doc).lists.get(this.sel.focus.list)?.zone || 'body';
    if (NOTE_ZONES.has(zone)) return false;
    const { doc, pos } = this.withoutSelection();
    const p = M.paraAt(doc, pos);
    const foot = kind === 'footnote';
    const number = countBefore(doc, kind, pos) + 1;
    const model = firstNote(doc, kind);
    const mp = model?.lists[0].paragraphs[0];
    const mAuto = mp?.items.find(it => !('t' in it) && it.kind === 'autoNum');
    const mText = mp?.items.find(it => 't' in it);
    const like = this.styleLike(foot ? '각주' : '미주', p);
    const ps = mp ? mp.ps : like.ps;
    const st = mp ? mp.st : like.st;
    const textCs = mText ? mText.cs : mp ? mp.ecs : like.cs;
    const tmp = M.newTmp();
    const autoTmp = M.newTmp();
    const auto = {
      tmp: autoTmp, c: `~${autoTmp}`, cs: mAuto ? mAuto.cs : textCs, kind: 'autoNum', numType: foot ? 'FOOTNOTE' : 'ENDNOTE',
      number, format: mAuto?.format || 'DIGIT', prefix: mAuto?.prefix || '', suffix: mAuto ? mAuto.suffix || '' : ')',
      sup: !!mAuto?.sup,
    };
    // the 각주/미주 모양 of the section decides the number's look (SYMBOL / USER_CHAR are laid out by the shape only)
    const shape = doc.sections[M.indexOf(doc).lists.get(pos.list)?.sec ?? 0]?.noteShapes?.[kind];
    if (shape) {
      auto.format = ['SYMBOL', 'USER_CHAR'].includes(shape.format) ? 'DIGIT' : shape.format;
      auto.prefix = shape.prefix || '';
      auto.suffix = shape.suffix || '';
      auto.sup = !!shape.sup;
    }
    const item = {
      tmp, c: `~${tmp}`, cs: M.shapeAt(p, pos.off), kind, number,
      lists: [{ tmp: M.newTmp(), vAlign: 'TOP', paragraphs: [{
        ps, st, pageBreak: false, columnBreak: false, ecs: textCs, tmp: M.newTmp(), items: [auto, { t: ' ', cs: textCs }],
      }] }],
    };
    const r = M.insertChunks(doc, pos, [[item]]);
    const caret = this.lastPos(`${item.c}:0`, r.doc);
    this.commit(r.doc, { anchor: caret, focus: caret });
    return true;
  },

  // 한글's Ctrl+N, N (각주) and Ctrl+N, E (미주). Returns true when the key was used.
  furnitureKey(e) {
    if (['Control', 'Shift', 'Alt', 'Meta'].includes(e.key)) return false;
    const chord = this.noteChord && Date.now() - this.noteChord < 2000;
    this.noteChord = 0;
    if (chord && !e.altKey && !e.metaKey && (e.code === 'KeyN' || e.code === 'KeyE')) {
      e.preventDefault();
      this.insertNote(e.code === 'KeyN' ? 'footnote' : 'endnote');
      return true;
    }
    if (e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey && e.code === 'KeyN') {
      e.preventDefault();
      this.noteChord = Date.now();
      return true;
    }
    return false;
  },
};

export function installFurniture(Editor) {
  Object.assign(Editor.prototype, methods);
}


// ------------------------------------------------------------------- UI --

// Wire the "쪽" toolbar (index.html #furniturebar). `ask` is app.js's small modal form.
export function setupFurnitureUi({ editor, ask, toast, $ }) {
  const apply = () => $('#fb-apply').value;
  const run = fn => () => { fn(); if (!document.querySelector('dialog.form')) editor.focus(); };
  const header = kind => () => {
    const r = editor.insertHeaderFooter(kind, apply());
    const label = kind === 'header' ? '머리말' : '꼬리말';
    if (r === 'existing') toast(`이미 있는 ${label}로 이동했습니다.`);
  };
  const note = kind => () => {
    if (!editor.insertNote(kind)) toast('머리말, 꼬리말, 각주, 미주 안에는 각주/미주를 넣을 수 없습니다.', 'error');
  };
  const pageNumber = async () => {
    const cur = editor.furnitureState().pageNumber;
    const side = cur && cur.sideChar ? 'dash' : 'none';
    const si = editor.focusSection();
    const r = await ask('쪽 번호 매기기', [
      { name: 'pos', label: '번호 위치', type: 'choice', value: cur?.pos || 'BOTTOM_CENTER', options: NUMBER_POSITIONS },
      { name: 'format', label: '번호 모양', type: 'choice', value: cur?.format || 'DIGIT', options: withCurrent(NUMBER_FORMATS, cur?.format || 'DIGIT') },
      { name: 'side', label: '줄표 넣기', type: 'choice', value: side, options: [['none', '넣지 않음'], ['dash', '- 1 -']] },
      { name: 'start', label: `${si + 1}구역의 시작 쪽 번호 (0: 앞 구역에 이어서)`, type: 'number', value: editor.doc.sections[si].pageStart || 0, min: 0, max: 65535 },
    ], '넣기');
    if (!r) return;
    editor.setPageNumber({ pos: r.pos, format: r.format, sideChar: r.side === 'dash' ? '-' : '' });
    editor.setPageStart(si, Math.max(0, Math.min(65535, Math.round(Number(r.start) || 0))));
  };
  const buttons = {
    '#fb-header': header('header'),
    '#fb-footer': header('footer'),
    '#fb-remove': () => { if (!editor.removeHeaderFooter()) toast('지울 머리말/꼬리말 안에 커서를 놓으세요.', 'error'); },
    '#fb-pagenum': pageNumber,
    '#fb-footnote': note('footnote'),
    '#fb-endnote': note('endnote'),
  };
  for (const [id, fn] of Object.entries(buttons)) {
    $(id).addEventListener('mousedown', e => e.preventDefault());
    $(id).addEventListener('click', run(fn));
  }
  return {
    refresh() {
      const st = editor.furnitureState();
      $('#fb-remove').disabled = !st.inHeaderFooter;
      $('#fb-footnote').disabled = !st.canNote;
      $('#fb-endnote').disabled = !st.canNote;
    },
  };
}
