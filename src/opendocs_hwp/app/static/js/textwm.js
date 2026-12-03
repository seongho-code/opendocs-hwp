// 글자 워터마크 (쪽 > 워터마크 넣기… > 글자 워터마크 탭): a big, pale, rotated text behind the body text of every page.
// Mirror of app/textwm.py (read its header for how it is stored: objects the formats can express, [추정] because the public
// format information does not say how 한글 itself stores one):
//   textbox  (default)  a 글상자 without line or fill, text wrap BEHIND_TEXT, placed against the paper, in the BOTH 바탕쪽
//   textart             the same place, a 글맵시
//   header              the 글상자 in the first 머리말 of the section
// Every object has `wm: true` (stored as the object description 글자 워터마크). 워터마크 지우기 removes them all.

import * as M from './model.js';
import { patchItem, rotBBox } from './objects.js';
import { geometry } from './layout.js';
import { h, row, select, number, open as openDlg } from './dlgkit.js';
import { setWatermark, hasWatermark } from './borders.js';

export const KINDS = [['textbox', '글상자 (바탕쪽)'], ['textart', '글맵시 (바탕쪽)'], ['header', '글상자 (머리말 안)']];
export const LAYOUTS = [['center', '가운데에 하나'], ['tile', '바둑판식으로 반복']];
export const DEFAULTS = { text: '', font: '함초롬돋움', size: 0, color: '#808080', transparency: 50, bold: true, angle: 315, layout: 'center', kind: 'textbox' };
const FONTS = ['함초롬돋움', '함초롬바탕', '맑은 고딕', '굴림', '바탕', '궁서', 'Arial', 'Times New Roman'];
const SIZES = [24, 36, 48, 60, 72, 96, 120, 160, 200, 300];
const MIN_PT = 8;
const MAX_PT = 400;
const MAX_TILES = 30;
const TEXT_MAX = 60;

// The problem with `spec`, or null.
export function checkSpec(spec) {
  const t = spec.text;
  if (typeof t !== 'string' || !t.length || t.length > TEXT_MAX || t !== t.trim() || /[\u0000-\u001f\u007f]/.test(t)) return `워터마크 글은 1자에서 ${TEXT_MAX}자까지이고 줄을 바꿀 수 없습니다.`;
  if (typeof spec.font !== 'string' || !spec.font.trim() || spec.font.length > 60) return '글꼴을 쓰세요.';
  if (!Number.isInteger(spec.size) || (spec.size !== 0 && (spec.size < MIN_PT || spec.size > MAX_PT))) return `글자 크기는 자동 맞춤이거나 ${MIN_PT}에서 ${MAX_PT}pt입니다.`;
  if (!/^#[0-9a-f]{6}$/i.test(spec.color)) return '글자 색이 올바르지 않습니다.';
  if (!Number.isInteger(spec.transparency) || spec.transparency < 0 || spec.transparency > 95) return '투명도는 0에서 95% 사이입니다.';
  if (!Number.isInteger(spec.angle) || spec.angle < 0 || spec.angle > 359) return '회전은 0에서 359도입니다.';
  if (!LAYOUTS.some(l => l[0] === spec.layout)) return '배치를 고르세요.';
  if (!KINDS.some(k => k[0] === spec.kind)) return '저장 방식을 고르세요.';
  return null;
}

export function shownColor(color, transparency) {
  const c = [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16));
  return `#${c.map(v => Math.round(v + (255 - v) * transparency / 100).toString(16).padStart(2, '0')).join('').toUpperCase()}`;
}

export function textWidth(text, pt) {
  let em = 0;
  for (const c of text) {
    const o = c.codePointAt(0);
    if (c === ' ') em += 0.32;
    else if (o < 0x80) em += c !== c.toLowerCase() ? 0.74 : 0.56;
    else em += 1;
  }
  return em * pt * 100;
}

export function paperSize(page) {
  const w = Math.round(page.width);
  const hh = Math.round(page.height);
  return page.landscape ? [hh, w] : [w, hh];
}

function fitSize(text, angle, [pw, ph]) {
  const unit = textWidth(text, 1) || 100;
  const th = angle * Math.PI / 180;
  let best = MIN_PT;
  for (let pt = MIN_PT; pt <= MAX_PT; pt += 2) {
    const w = unit * pt * 1.08 + 400;
    const hh = pt * 100 * 1.4;
    const bw = Math.abs(w * Math.cos(th)) + Math.abs(hh * Math.sin(th));
    const bh = Math.abs(w * Math.sin(th)) + Math.abs(hh * Math.cos(th));
    if (bw <= pw * 0.8 && bh <= ph * 0.8) best = pt; else break;
  }
  return best;
}

function tileSize(text, [pw]) {
  const unit = textWidth(text, 1) || 100;
  return Math.max(MIN_PT, Math.min(MAX_PT, Math.floor(Math.floor(pw / 4 / unit) / 2) * 2 || MIN_PT));
}

const posOf = extra => ({ vertRelTo: 'PAPER', horzRelTo: 'PAPER', vertAlign: 'TOP', horzAlign: 'LEFT', vertOffset: 0, horzOffset: 0,
  flowWithText: false, allowOverlap: true, textWrap: 'BEHIND_TEXT', textFlow: 'BOTH_SIDES', ...extra });

function newShape(spec, n, cw, ch, place, cs, ps) {
  const tmp = M.newTmp();
  const color = shownColor(spec.color, spec.transparency);
  let item = { tmp, c: `~${tmp}`, cs: 0, kind: 'shape', inline: false, width: cw, height: ch, zOrder: n + 1, outMargin: [0, 0, 0, 0], pos: posOf(place), wm: true };
  if (spec.kind === 'textart') {
    item.shape = { type: 'textart', orig: [cw, ch], m: [1, 0, 0, 0, 1, 0], fill: { color },
      textart: { text: spec.text, fontName: spec.font, fontStyle: spec.bold ? 'BOLD' : 'REGULAR', fontType: 'TTF', textShape: 'PLAIN', lineSpacing: 120,
        charSpacing: 100, align: 'CENTER', pts: null } };
  } else {
    item.shape = { type: 'rect', orig: [cw, ch], m: [1, 0, 0, 0, 1, 0], box: [0, 0, cw, ch], radius: 0, text: { list: 0, margin: [0, 0, 0, 0] } };
    item.lists = [{ tmp: M.newTmp(), vAlign: 'CENTER', paragraphs: [{ ps, st: 0, pageBreak: false, columnBreak: false, ecs: cs, tmp: M.newTmp(), items: [{ t: spec.text, cs }] }] }];
  }
  if (spec.angle) item = patchItem(item, { angle: spec.angle });
  return item;
}

// The shape items for `spec` on a paper of the given size. Adds the character and paragraph shapes to `doc`'s tables
// (append-only, like every other definition the editor makes).
export function buildItems(editor, doc, spec, paper) {
  const pt = spec.size || (spec.layout === 'tile' ? tileSize(spec.text, paper) : fitSize(spec.text, spec.angle, paper));
  const cs = editor.derive(doc.charShapes, 0, { faces: Array(7).fill(spec.font), size: pt * 100, color: shownColor(spec.color, spec.transparency), bold: spec.bold, italic: false });
  const ps = editor.derive(doc.paraShapes, 0, { align: 'CENTER', lineValue: 100 });
  const cw = Math.round(textWidth(spec.text, pt) * 1.08) + 400;
  const ch = Math.round(pt * 100 * 1.4);
  const [pw, ph] = paper;
  if (spec.layout === 'center') return [newShape(spec, 0, cw, ch, { vertAlign: 'CENTER', horzAlign: 'CENTER' }, cs, ps)];
  const [bw, bh] = rotBBox([cw, ch], spec.angle);
  const gx = Math.round(bw * 1.15);
  const gy = Math.round(bh * 1.9);
  let cols = Math.max(1, Math.floor((pw - bw) / gx) + 1);
  let rows = Math.max(1, Math.floor((ph - bh) / gy) + 1);
  while (cols * rows > MAX_TILES && (cols > 1 || rows > 1)) {
    if (cols >= rows && cols > 1) cols -= 1; else rows -= 1;
  }
  const x0 = Math.max(0, Math.floor((pw - ((cols - 1) * gx + bw)) / 2));
  const y0 = Math.max(0, Math.floor((ph - ((rows - 1) * gy + bh)) / 2));
  const items = [];
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const shift = r % 2 && cols > 1 && x0 + (cols - 1) * gx + Math.floor(gx / 2) + bw <= pw ? Math.floor(gx / 2) : 0;
      items.push(newShape(spec, items.length, cw, ch, { horzOffset: x0 + c * gx + shift, vertOffset: y0 + r * gy }, cs, ps));
    }
  }
  return items;
}

// -------------------------------------------------------------- the model --

const mapParas = (paragraphs, fn) => {
  let changed = false;
  const out = paragraphs.map(p => {
    const q = fn(p);
    if (q !== p) changed = true;
    return q;
  });
  return changed ? out : paragraphs;
};

// `paragraphs` without the text watermark objects: {paragraphs, removed}.
function strip(paragraphs) {
  let removed = 0;
  const walk = ps => mapParas(ps, p => {
    let items = p.items;
    if (items.some(it => it.wm)) {
      items = items.filter(it => { if (it.wm) { removed += 1; return false; } return true; });
    }
    items = items.map(it => {
      if (!it.lists) return it;
      const lists = it.lists.map(l => { const q = walk(l.paragraphs); return q === l.paragraphs ? l : { ...l, paragraphs: q }; });
      return lists.every((l, i) => l === it.lists[i]) ? it : { ...it, lists };
    });
    return items.length === p.items.length && items.every((it, i) => it === p.items[i]) ? p : { ...p, items, lines: null };
  });
  return { paragraphs: walk(paragraphs), removed };
}

// Every text watermark object: [{item, zone: 'master' | 'body', si}].
export function findAll(doc) {
  const out = [];
  const walk = (ps, si, zone) => {
    for (const p of ps) {
      for (const it of p.items) {
        if (it.wm) out.push({ item: it, si, zone });
        for (const l of it.lists || []) walk(l.paragraphs, si, zone);
      }
    }
  };
  doc.sections.forEach((s, si) => {
    walk(s.paragraphs, si, 'body');
    for (const mp of s.masterPages || []) walk(mp.paragraphs, si, 'master');
  });
  return out;
}

export const hasTextWatermark = doc => findAll(doc).length > 0;

// `doc` without any text watermark: {doc, removed}.
export function withoutTextWatermark(doc) {
  let removed = 0;
  const sections = doc.sections.map(s => {
    const body = strip(s.paragraphs);
    removed += body.removed;
    let masterPages = s.masterPages;
    if (masterPages?.length) {
      const kept = [];
      for (const mp of masterPages) {
        const r = strip(mp.paragraphs);
        removed += r.removed;
        if (r.removed && r.paragraphs.every(p => !p.items.length)) continue; // a page that only held the watermark
        kept.push(r.removed ? { ...mp, paragraphs: r.paragraphs } : mp);
      }
      if (kept.length !== masterPages.length || kept.some((m, i) => m !== masterPages[i])) masterPages = kept;
    }
    if (!body.removed && masterPages === s.masterPages) return s;
    return { ...s, paragraphs: body.paragraphs, masterPages };
  });
  return { doc: removed ? { ...doc, sections } : doc, removed };
}

// Put the text watermark `spec` in the caret's section (an earlier one is replaced). Returns null or the problem.
export function setTextWatermark(editor, spec) {
  const bad = checkSpec(spec);
  if (bad) return bad;
  if (editor.readOnly) return '이 문서는 고칠 수 없습니다.';
  const si = editor.pageSection();
  const { doc: base } = withoutTextWatermark(editor.doc);
  const doc = { ...base, charShapes: base.charShapes, paraShapes: base.paraShapes };
  const sec = doc.sections[si];
  const items = buildItems(editor, doc, spec, paperSize(sec.page));
  let next;
  if (spec.kind === 'header') {
    const at = sec.paragraphs.findIndex(p => p.items.some(it => it.kind === 'header' && it.lists?.length));
    if (at < 0) return '머리말 안의 글자 워터마크는 머리말이 있어야 합니다. 먼저 쪽 > 머리말을 만드세요.';
    const p = sec.paragraphs[at];
    const hi = p.items.findIndex(it => it.kind === 'header' && it.lists?.length);
    const head = p.items[hi];
    const l0 = head.lists[0];
    const lp = l0.paragraphs[0];
    const lists = [{ ...l0, paragraphs: [{ ...lp, items: [...lp.items, ...items], lines: null }, ...l0.paragraphs.slice(1)] }, ...head.lists.slice(1)];
    const pItems = p.items.slice();
    pItems[hi] = { ...head, lists };
    next = { ...doc, sections: doc.sections.map((s, i) => (i === si ? { ...s, paragraphs: s.paragraphs.map((q, j) => (j === at ? { ...p, items: pItems, lines: null } : q)) } : s)) };
  } else {
    const own = sec.masterPages || [];
    let k = own.findIndex(mp => mp.type === 'BOTH');
    let pages = own;
    if (k < 0) {
      const g = geometry(sec);
      const like = editor.styleLike('바탕글', sec.paragraphs[0]);
      pages = [...own, { tmp: M.newTmp(), type: 'BOTH', pageNumber: 0, pageDuplicate: false, pageFront: false, width: Math.round(g.body.w), height: Math.round(g.body.h),
        paragraphs: [{ ps: like.ps, st: like.st, pageBreak: false, columnBreak: false, ecs: like.cs, items: [], tmp: M.newTmp() }] }];
      k = pages.length - 1;
    }
    if (pages.length > 8) return '바탕쪽은 구역마다 8개까지 만들 수 있습니다.';
    const mp = pages[k];
    const p0 = mp.paragraphs[0];
    const masterPages = pages.map((m, i) => (i === k ? { ...mp, paragraphs: [{ ...p0, items: [...p0.items, ...items], lines: null }, ...mp.paragraphs.slice(1)] } : m));
    next = { ...doc, sections: doc.sections.map((s, i) => (i === si ? { ...s, masterPages } : s)) };
  }
  editor.commit(next, editor.sel);
  return null;
}

// 워터마크 지우기: the page background picture and the text watermark objects. Returns what was removed.
export function clearTextWatermark(editor) {
  const { doc, removed } = withoutTextWatermark(editor.doc);
  if (!removed) return 0;
  const sel = editor.sel;
  const ok = p => { try { return M.paraAt(doc, p) && p.off <= M.paraLen(M.paraAt(doc, p)); } catch (err) { return false; } };
  const home = editor.firstPos('s0', doc);
  editor.masterEdit = null;
  editor.commit(doc, ok(sel.anchor) && ok(sel.focus) && !editor.masterRoot(sel.focus.list, doc) ? sel : { anchor: home, focus: home });
  return removed;
}

export const anyWatermark = editor => hasWatermark(editor) || hasTextWatermark(editor.doc);

// The settings of the first text watermark of the document (for the dialog), or null.
export function currentSpec(doc) {
  const all = findAll(doc);
  if (!all.length) return null;
  const it = all[0].item;
  const sh = it.shape;
  let text = '';
  let cs = null;
  if (sh.type === 'textart') text = sh.textart.text;
  else {
    const t = it.lists?.[0]?.paragraphs?.[0]?.items?.find(i => 't' in i);
    text = t?.t || '';
    cs = t ? doc.charShapes[t.cs] : null;
  }
  return { ...DEFAULTS, text, font: cs?.faces?.[0] || sh.textart?.fontName || DEFAULTS.font, size: cs ? Math.round(cs.size / 100) : 0,
    color: (cs?.color || sh.fill?.color || DEFAULTS.color).toUpperCase(), transparency: 0, bold: !!(cs ? cs.bold : sh.textart?.fontStyle?.startsWith('BOLD')),
    angle: it.angle || 0, layout: all.length > 1 ? 'tile' : 'center', kind: sh.type === 'textart' ? 'textart' : all[0].zone === 'body' ? 'header' : 'textbox' };
}

// ---------------------------------------------------------------- dialog --

const checkbox = (id, checked) => h('input', { id, type: 'checkbox', checked: !!checked });

// 쪽 > 워터마크 넣기…: 그림 워터마크 (the picture file becomes the page background with the watermark effect) and
// 글자 워터마크 (this module). Choosing a picture file applies it at once; 설정 applies the 글자 tab.
export function openWatermarkDialog(editor, { toast = () => {} } = {}) {
  const cur = currentSpec(editor.doc);
  const spec = { ...DEFAULTS, text: '대외비', ...(cur || {}) };
  const sizeOpts = [['0', '자동 맞춤'], ...SIZES.map(s => [String(s), `${s}pt`])];
  if (spec.size && !SIZES.includes(spec.size)) sizeOpts.push([String(spec.size), `${spec.size}pt`]);
  const hasHeader = editor.doc.sections[editor.pageSection()]?.paragraphs.some(p => p.items.some(it => it.kind === 'header'));
  const kindSelect = select('wmt-kind', KINDS.map(([v, l]) => [v, v === 'header' && !hasHeader ? `${l} (머리말 없음)` : l]), spec.kind);
  const preview = h('div', { class: 'wm-preview', id: 'wmt-preview' });
  const file = h('input', { id: 'wm-file', type: 'file', accept: 'image/png,image/jpeg,image/gif,image/bmp' });
  const pictureNote = h('p', { class: 'dlg-note', text: '그림 파일을 고르면 지금 구역의 모든 쪽 배경에 가운데로 놓고 워터마크 효과(밝기 70, 대비 -70)를 줍니다. 쪽 테두리와 배경색은 그대로입니다.' });
  const pictureRows = [row('그림 파일', file), pictureNote];
  const textRows = [
    row('글', h('input', { id: 'wmt-text', type: 'text', value: spec.text, maxlength: String(TEXT_MAX), class: 'wide' })),
    row('글꼴', h('input', { id: 'wmt-font', type: 'text', value: spec.font, list: 'wmt-fonts', class: 'wide' }), h('datalist', { id: 'wmt-fonts' }, ...FONTS.map(f => h('option', { value: f })))),
    row('크기', select('wmt-size', sizeOpts, String(spec.size)), h('label', {}, checkbox('wmt-bold', spec.bold), ' 굵게')),
    row('글자 색', h('input', { id: 'wmt-color', type: 'color', value: spec.color.toLowerCase() })),
    row('투명도 (%)', number('wmt-trans', spec.transparency, { min: 0, max: 95, step: 5 })),
    row('회전 (도, 시계 방향)', number('wmt-angle', spec.angle, { min: 0, max: 359, step: 5 }), h('span', { class: 'dim', text: ' 315 = 오른쪽 위로 비스듬히' })),
    row('배치', select('wmt-layout', LAYOUTS, spec.layout)),
    row('저장 방식 [추정]', kindSelect),
    preview,
  ];
  const read = d => ({
    text: d.querySelector('#wmt-text').value.trim(), font: d.querySelector('#wmt-font').value.trim(), size: Number(d.querySelector('#wmt-size').value),
    color: d.querySelector('#wmt-color').value, transparency: Math.round(Number(d.querySelector('#wmt-trans').value)), bold: d.querySelector('#wmt-bold').checked,
    angle: Math.round(Number(d.querySelector('#wmt-angle').value)), layout: d.querySelector('#wmt-layout').value, kind: d.querySelector('#wmt-kind').value,
  });
  const dlg = openDlg(editor, {
    id: 'wm-dialog', title: '워터마크 넣기', okLabel: '설정',
    tabs: [['그림 워터마크', pictureRows], ['글자 워터마크', textRows]],
    onApply: d => {
      const active = d.querySelector('[role=tab][aria-selected=true]');
      if (active?.id.endsWith('tab0')) return '그림 파일을 고르면 바로 적용됩니다. 글자 워터마크 탭에서 설정하세요.';
      const bad = setTextWatermark(editor, read(d));
      if (bad) return bad;
      toast('글자 워터마크를 넣었습니다. 지우려면 쪽 > 워터마크 지우기를 누르세요.');
      return null;
    },
  });
  // a page with the text turned, as a rough preview (the real look is in the pages)
  const draw = () => {
    const s = read(dlg);
    const pg = editor.doc.sections[editor.pageSection()]?.page;
    const [pw, ph] = pg ? paperSize(pg) : [59528, 84188];
    const k = 150 / pw;
    const pt = s.size || (s.layout === 'tile' ? tileSize(s.text || ' ', [pw, ph]) : fitSize(s.text || ' ', s.angle, [pw, ph]));
    const color = /^#[0-9a-f]{6}$/i.test(s.color) ? shownColor(s.color, Math.max(0, Math.min(95, s.transparency || 0))) : '#cccccc';
    const spots = s.layout === 'center' ? [[pw / 2, ph / 2]] : [[pw * 0.3, ph * 0.2], [pw * 0.7, ph * 0.35], [pw * 0.3, ph * 0.5], [pw * 0.7, ph * 0.65], [pw * 0.3, ph * 0.8]];
    const font = String(s.font || '').replace(/[<>"&]/g, '');
    const txt = String(s.text || '').replace(/[<>&]/g, c => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;' }[c]));
    preview.innerHTML = `<svg viewBox="0 0 ${pw * k} ${ph * k}" width="${pw * k}" height="${ph * k}" style="background:#fff;border:1px solid #aaa">${spots.map(([x, y]) =>
      `<text x="${x * k}" y="${y * k}" text-anchor="middle" dominant-baseline="central" fill="${color}" font-family="${font}" font-weight="${s.bold ? 700 : 400}" font-size="${pt * 100 * k}" transform="rotate(${s.angle || 0} ${x * k} ${y * k})">${txt}</text>`).join('')}</svg>`;
  };
  if (cur) dlg.querySelector('#wm-dialog-tab1').click();
  dlg.addEventListener('input', draw);
  dlg.addEventListener('change', draw);
  draw();
  file.addEventListener('change', async () => {
    const f = file.files?.[0];
    if (!f) return;
    try {
      setWatermark(editor, await editor.uploadImage(f));
      toast('쪽 배경에 워터마크 그림을 넣었습니다.');
      dlg.close();
    } catch (err) {
      toast(`워터마크를 넣을 수 없습니다: ${err.message}`, 'error');
    }
  });
  return dlg;
}
