// 문단 첫 글자 장식 (서식 > 문단 첫 글자 장식): the first letter of a paragraph, large, with the text running around it.
//
// Storage ([추정], see docs/editor-notes.md): the letter moves out of the paragraph into a floating 글상자 (a `shape`
// item that holds one paragraph with the letter) anchored at the start of the paragraph, wrapped by the text
// (textWrap SQUARE, anchored to the paragraph, 0 offset from its left edge). The item carries `dropcap`:
// 'DoubleLine' (2줄) | 'TripleLine' (3줄) | 'Margin' (여백). HWPX writes it as the shape's `dropcapstyle`
// attribute, both formats also in the object description (app/objects.py, dropcap.py).
// 2줄/3줄: the box is as tall as that many lines of the paragraph and sits at the start of the text, which flows
// around it. 여백: the box is 2 lines tall and hangs in the left margin, outside the text.
// Removing it puts the letter back into the paragraph (with the character shape it had before it was enlarged).

import * as M from './model.js';
import { indexLines } from './layout.js';
import { h, row, select, open as openDialog } from './dlgkit.js';
import { MM, newOid } from './objects.js';

export const DROPCAP_STYLES = [['', '없음'], ['DoubleLine', '2줄'], ['TripleLine', '3줄'], ['Margin', '여백']];
const LINES = { DoubleLine: 2, TripleLine: 3, Margin: 2 };
const LINE_STYLES = [['NONE', '없음'], ['SOLID', '실선'], ['DOT', '파선'], ['DASH', '점선'], ['DOUBLE_SLIM', '이중선']];
const BODY_LIST = /^s\d+$/;
const DEFAULT_GAP = Math.round(2 * MM); // 2 mm between the letter and the text

// Width of the letter's box: a full-width letter is one em wide, a Latin one about two thirds.
function advance(ch, size) {
  const c = ch.codePointAt(0);
  const narrow = c < 0x2000 && !/\p{Script=Hangul}/u.test(ch);
  return Math.round(size * (narrow ? (/[A-Z]/.test(ch) ? 0.72 : 0.62) : 1));
}

const methods = {
  // The drop cap box of a paragraph: {item, index} or null.
  dropCapOf(p) {
    const index = p.items.findIndex(it => !('t' in it) && it.kind === 'shape' && it.dropcap && it.lists?.[0]);
    return index < 0 ? null : { item: p.items[index], index };
  },

  // The height of the first line of the paragraph in HWPUNIT (the layout's, else computed from the shape).
  firstLineHeight(pos, p) {
    const recs = this.layout ? indexLines(this.layout).byPara.get(`${pos.list}#${pos.para}`) : null;
    const line = recs?.[0]?.line;
    if (line && line.height > 0) return line.height;
    const cs = M.shapeAt(p, 0);
    const ps = this.env.ps(p.ps);
    const size = this.env.cs(cs).size || 1000;
    return Math.round(size * (ps.lineType === 'PERCENT' ? (ps.lineValue || 160) / 100 : 1.6));
  },

  // The current options of the drop cap of the caret's paragraph (for the dialog).
  dropCapOptions() {
    const pos = this.strip(this.sel.focus);
    const p = M.paraAt(this.doc, pos);
    const found = p && this.dropCapOf(p);
    if (!found) return { style: '', face: '', color: '', fill: '#FFFFFF', hasFill: true, line: 'SOLID', lineColor: '#000000', lineWidth: 33, gap: DEFAULT_GAP, size: 0 };
    const it = found.item;
    const sh = it.shape || {};
    const lp = it.lists[0].paragraphs[0];
    const cs = this.env.cs(lp?.items.find(x => 't' in x)?.cs ?? lp?.ecs ?? 0);
    return {
      style: it.dropcap, face: cs.faces?.[0] || '', color: cs.color || '#000000', fill: sh.fill?.color || '#FFFFFF', hasFill: !!sh.fill,
      line: sh.line?.style || 'NONE', lineColor: sh.line?.color || '#000000', lineWidth: sh.line?.width ?? 33, gap: it.outMargin?.[1] ?? DEFAULT_GAP,
      size: cs.size || 0,
    };
  },

  // Put the drop cap on the caret's paragraph: opts {style, face, color, fill|null, line: {style, color, width}|null, gap}.
  // style '' removes it. Returns an error message or null.
  setDropCap(opts) {
    if (this.readOnly) return '읽기 전용 문서는 고칠 수 없습니다.';
    const pos = this.strip(this.sel.focus);
    if (!BODY_LIST.test(pos.list)) return '문단 첫 글자 장식은 본문의 문단에만 넣을 수 있습니다.';
    const style = opts.style || '';
    if (style && !LINES[style]) return '알 수 없는 장식 모양입니다.';
    let doc = this.doc;
    let p = M.paraAt(doc, pos);
    if (!p) return '문단을 찾을 수 없습니다.';
    const old = this.dropCapOf(p);
    if (old) {
      // put the letter back first (a changed drop cap is made again from the plain paragraph)
      const lp = old.item.lists[0].paragraphs[0];
      const run = lp.items.find(x => 't' in x);
      // with the shape of the text that follows it, else the shape it was enlarged from
      const following = p.items.slice(old.index + 1).find(x => 't' in x);
      const back = run ? [{ t: run.t, cs: following?.cs ?? this.doc.charShapes[run.cs]?.base ?? run.cs }] : [];
      p = M.replaceInPara(p, M.offsetOfItem(p, old.index), M.offsetOfItem(p, old.index) + 1, back);
      doc = M.withPara(doc, pos.list, pos.para, p);
    }
    if (!style) {
      if (!old) return null;
      this.commit(doc, { anchor: { ...pos, off: Math.min(pos.off, M.paraLen(p)) }, focus: { ...pos, off: Math.min(pos.off, M.paraLen(p)) } });
      return null;
    }
    // the letter: the first character of the text
    const start = M.canonical(p, 0);
    const at = M.itemAt(p, start);
    if (!at || !('t' in at.it)) return '문단이 글자로 시작하지 않습니다.';
    const ch = String.fromCodePoint(at.it.t.codePointAt(at.start === start ? 0 : start - at.start));
    if (/\s/.test(ch)) return '첫 글자가 빈칸입니다.';
    const cs0 = at.it.cs;
    const lineH = this.firstLineHeight({ list: pos.list, para: pos.para }, p);
    const n = LINES[style];
    const H = Math.round(lineH * n);
    const size = Math.max(100, Math.floor(H / 1.25 / 10) * 10);
    const gap = Number.isFinite(opts.gap) && opts.gap >= 0 ? Math.min(Math.round(opts.gap), 28345) : DEFAULT_GAP;
    const W = advance(ch, size) + 2 * 141;
    const ch2 = { size };
    if (opts.face) ch2.faces = Array(7).fill(opts.face);
    if (opts.color) ch2.color = opts.color.toUpperCase();
    const letterCs = this.derive(doc.charShapes, cs0, ch2);
    const st0 = (doc.styles || [])[0];
    const baseShape = st0 && doc.paraShapes[st0.paraShape] && !doc.paraShapes[st0.paraShape].gap ? st0.paraShape : p.ps;
    const boxPs = this.derive(doc.paraShapes, baseShape, { align: 'CENTER', left: 0, right: 0, indent: 0, before: 0, after: 0,
      lineType: 'PERCENT', lineValue: 100, heading: { type: 'NONE', id: 0, level: 0 } });
    const tmp = M.newTmp();
    const line = opts.line && opts.line.style && opts.line.style !== 'NONE'
      ? { color: (opts.line.color || '#000000').toUpperCase(), width: Math.max(0, Math.round(opts.line.width ?? 33)), style: opts.line.style } : null;
    const shape = { type: 'rect', orig: [W, H], m: [1, 0, 0, 0, 1, 0], box: [0, 0, W, H], radius: 0, text: { list: 0, margin: [141, 141, 0, 0] } };
    if (line) shape.line = line;
    if (opts.fill) shape.fill = { color: opts.fill.toUpperCase() };
    const item = {
      tmp, c: `~${tmp}`, cs: cs0, kind: 'shape', inline: false, width: W, height: H, zOrder: this.nextZ(), outMargin: [0, gap, 0, 0],
      oid: newOid(), dropcap: style,
      pos: { vertRelTo: 'PARA', vertAlign: 'TOP', vertOffset: 0, horzRelTo: 'PARA', horzAlign: 'LEFT',
        horzOffset: style === 'Margin' ? -(W + gap) : 0, flowWithText: false, allowOverlap: false, textWrap: 'SQUARE', textFlow: 'BOTH_SIDES' },
      shape,
      lists: [{ tmp: M.newTmp(), vAlign: 'CENTER', paragraphs: [{ ps: boxPs, st: st0 ? st0.id : p.st, pageBreak: false, columnBreak: false,
        ecs: letterCs, items: [{ t: ch, cs: letterCs }], tmp: M.newTmp() }] }],
    };
    const next = M.replaceInPara(p, start, start + ch.length, [item]);
    doc = M.withPara(doc, pos.list, pos.para, next);
    const caret = { list: pos.list, para: pos.para, off: M.canonical(next, 0) + 1 };
    this.commit(doc, { anchor: caret, focus: caret });
    return null;
  },
};

export function installDropCap(Editor) {
  Object.assign(Editor.prototype, methods);
}

export function openDropCapDialog(editor, toast) {
  const pos = editor.strip(editor.sel.focus);
  if (!BODY_LIST.test(pos.list)) { toast('문단 첫 글자 장식은 본문의 문단에만 넣을 수 있습니다.', 'error'); return null; }
  const cur = editor.dropCapOptions();
  const mm = v => Number((v / MM).toFixed(2));
  const style = h('span', { class: 'checks', role: 'radiogroup' },
    ...DROPCAP_STYLES.map(([v, label]) => h('label', { class: 'inline' }, h('input', { type: 'radio', name: 'dc-style', value: v, id: `dc-style-${v || 'none'}`, checked: v === cur.style }), ` ${label}`)));
  const face = h('input', { id: 'dc-face', list: 'fmt-faces', value: cur.face, spellcheck: 'false', autocomplete: 'off', class: 'w-face' });
  const color = h('input', { id: 'dc-color', type: 'color', value: cur.color || '#000000' });
  const hasFill = h('input', { id: 'dc-hasfill', type: 'checkbox', checked: cur.hasFill });
  const fill = h('input', { id: 'dc-fill', type: 'color', value: cur.fill });
  const lineStyle = select('dc-line', LINE_STYLES, LINE_STYLES.some(([v]) => v === cur.line) ? cur.line : 'SOLID');
  const lineColor = h('input', { id: 'dc-linecolor', type: 'color', value: cur.lineColor });
  const lineWidth = h('input', { id: 'dc-linewidth', type: 'number', class: 'num small', min: '0', max: '5', step: '0.01', value: String(mm(cur.lineWidth)) });
  const gap = h('input', { id: 'dc-gap', type: 'number', class: 'num small', min: '0', max: '100', step: '0.5', value: String(mm(cur.gap)) });
  return openDialog(editor, {
    id: 'dropcap-dialog', title: '문단 첫 글자 장식', okLabel: '설정',
    rows: [row('모양', style), row('글꼴', face), row('글자 색', color),
      row('면 색', hasFill, fill), row('테두리', lineStyle, lineColor, h('label', { class: 'inline' }, '굵기(mm)', lineWidth)),
      row('본문과의 간격 (mm)', gap)],
    extra: h('div', { class: 'info', text: '첫 글자를 글상자에 담아 문단 앞에 두고 본문이 그 둘레로 흐르게 합니다(어울림). 없음을 고르면 글자를 문단에 되돌립니다.' }),
    onApply: dlg => {
      const v = dlg.querySelector('input[name="dc-style"]:checked')?.value ?? '';
      const w = Number(lineWidth.value);
      const g = Number(gap.value);
      if (!(w >= 0) || !(g >= 0)) return '간격과 굵기는 0 이상의 수로 쓰세요.';
      return editor.setDropCap({ style: v, face: face.value.trim(), color: color.value, fill: hasFill.checked ? fill.value : null,
        line: { style: lineStyle.value, color: lineColor.value, width: Math.round(w * MM) }, gap: Math.round(g * MM) });
    },
  });
}
