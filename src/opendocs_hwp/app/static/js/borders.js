// Borders and backgrounds in dialogs: the line/fill panel used by 문단 모양 (문단 테두리/배경), 글자 모양
// (글자 테두리/배경) and 쪽 테두리/배경, and the 쪽 테두리/배경 dialog with its editor methods.
//
// A border fill is {id, base, sides: {left, right, top, bottom, diagonal: {type, width (mm), color}}, fill}; the
// editor never changes one, `editor.borderFillWith(baseId, {sides, fill})` finds an equal one or appends a new
// one (see table-editor.js); the server adds the new ones on saving (app/common.py new_border_fills).
// Page borders are `doc.sections[k].pageBorder` {BOTH|EVEN|ODD: {borderFill, textBorder, headerInside,
// footerInside, fillArea, offset}} (see app/styles.py).

import { h, select, number, row, open } from './dlgkit.js';
import * as M from './model.js';
import * as U from './units.js';
import { EFFECT_NAMES, WATERMARK, isWatermark } from './picfx.js';

export const LINE_TYPES = [['NONE', '없음'], ['SOLID', '실선'], ['DOT', '파선'], ['DASH', '점선'], ['DASH_DOT', '일점 쇄선'],
  ['DASH_DOT_DOT', '이점 쇄선'], ['LONG_DASH', '긴 파선'], ['CIRCLE', '원형 점선'], ['DOUBLE_SLIM', '이중선'],
  ['SLIM_THICK', '얇고 굵은 이중선'], ['THICK_SLIM', '굵고 얇은 이중선'], ['SLIM_THICK_SLIM', '삼중선']];
export const WIDTHS = [0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0];
export const SIDE_LABELS = [['top', '위쪽'], ['bottom', '아래쪽'], ['left', '왼쪽'], ['right', '오른쪽']];
const NONE_SIDE = { type: 'NONE', width: 0.1, color: '#000000' };

const nearestWidth = w => WIDTHS.reduce((a, b) => (Math.abs(b - w) < Math.abs(a - w) ? b : a), WIDTHS[1]);
// Lengths in the dialogs are in the unit of 환경 설정 (js/units.js).
export const mm = U.fromUnits;
export const toUnits = U.toUnits;

// What a panel starts with for border fill `id`: {sides: {top, bottom, left, right}, fill}.
export function initialBorder(doc, id) {
  const bf = doc.borderFills?.[id];
  const sides = {};
  for (const [k] of SIDE_LABELS) {
    const s = bf?.sides?.[k];
    sides[k] = s && s.type !== 'NONE' ? { type: s.type, width: nearestWidth(s.width), color: (s.color || '#000000').toUpperCase() } : { ...NONE_SIDE };
  }
  return { sides, fill: bf?.fill ? bf.fill.toUpperCase() : null };
}

export const sameBorder = (a, b) => (a.fill || '') === (b.fill || '') &&
  SIDE_LABELS.every(([k]) => a.sides[k].type === b.sides[k].type &&
    (a.sides[k].type === 'NONE' || (a.sides[k].width === b.sides[k].width && a.sides[k].color === b.sides[k].color)));

const typeOptions = init => {
  const known = new Set(LINE_TYPES.map(([v]) => v));
  const extra = new Set(Object.values(init.sides).map(s => s.type).filter(t => !known.has(t)));
  return [...LINE_TYPES, ...[...extra].map(t => [t, t])];
};

// The rows of a border panel with ids `<p>-<side>-type|width|color`, `<p>-all-*` (and `<p>-all-set`, which copies
// them to the four sides) and `<p>-fill`, `<p>-fill-none`. `wire(dlg)` connects the "all" button.
export function borderPanel(p, init, { fill = true } = {}) {
  const types = typeOptions(init);
  const widthOptions = WIDTHS.map(w => [String(w), `${w} mm`]);
  const line = (key, label, s) => row(label,
    select(`${p}-${key}-type`, types, s.type),
    select(`${p}-${key}-width`, widthOptions, String(s.width)),
    h('input', { id: `${p}-${key}-color`, type: 'color', value: s.color.toLowerCase() }));
  const rows = [
    line('all', '모두', { type: 'SOLID', width: 0.12, color: '#000000' }),
    h('div', { class: 'row' }, h('span', { class: 'lbl' }), h('button', { type: 'button', id: `${p}-all-set`, text: '네 변에 같게 적용' })),
    ...SIDE_LABELS.map(([k, label]) => line(k, label, init.sides[k])),
  ];
  if (fill) {
    rows.push(row('배경 색', h('input', { id: `${p}-fill`, type: 'color', value: (init.fill || '#ffff99').toLowerCase() }),
      h('label', { class: 'inline' }, h('input', { id: `${p}-fill-none`, type: 'checkbox', checked: !init.fill }), ' 없음')));
  }
  const wire = dlg => {
    const q = id => dlg.querySelector(`#${id}`);
    q(`${p}-all-set`).addEventListener('click', () => {
      for (const [k] of SIDE_LABELS) {
        for (const f of ['type', 'width', 'color']) q(`${p}-${k}-${f}`).value = q(`${p}-all-${f}`).value;
      }
    });
    q(`${p}-fill`)?.addEventListener('input', () => { q(`${p}-fill-none`).checked = false; });
  };
  return { rows, wire };
}

// The values in a panel: {sides, fill}.
export function readBorder(dlg, p, withFill = true) {
  const q = id => dlg.querySelector(`#${id}`);
  const sides = {};
  for (const [k] of SIDE_LABELS) {
    const type = q(`${p}-${k}-type`).value;
    sides[k] = type === 'NONE' ? { ...NONE_SIDE } : { type, width: Number(q(`${p}-${k}-width`).value), color: q(`${p}-${k}-color`).value.toUpperCase() };
  }
  const fill = withFill && !q(`${p}-fill-none`).checked ? q(`${p}-fill`).value.toUpperCase() : null;
  return { sides, fill };
}

// The id of the border fill that draws `value` ({sides, fill}) starting from the look of `baseId`.
export function borderFillFor(editor, baseId, value) {
  const table = editor.doc.borderFills;
  const base = table[baseId] ? baseId : Number(Object.keys(table)[0]) || 1;
  const change = { sides: value.sides, fill: value.fill };
  if ('image' in value) change.image = value.image;
  return editor.borderFillWith(base, change);
}

// -------------------------------------------------------- picture fill --

export const FILL_MODES = [['TILE', '바둑판식으로 배열'], ['TILE_HORZ_TOP', '위쪽 가로로 반복'], ['TILE_HORZ_BOTTOM', '아래쪽 가로로 반복'],
  ['TILE_VERT_LEFT', '왼쪽 세로로 반복'], ['TILE_VERT_RIGHT', '오른쪽 세로로 반복'], ['TOTAL', '크기에 맞추어'], ['ZOOM', '확대하여 채우기'],
  ['CENTER', '가운데로'], ['CENTER_TOP', '가운데 위로'], ['CENTER_BOTTOM', '가운데 아래로'], ['LEFT_CENTER', '왼쪽 가운데로'],
  ['LEFT_TOP', '왼쪽 위로'], ['LEFT_BOTTOM', '왼쪽 아래로'], ['RIGHT_CENTER', '오른쪽 가운데로'], ['RIGHT_TOP', '오른쪽 위로'],
  ['RIGHT_BOTTOM', '오른쪽 아래로']];
const WATERMARK_CHOICE = 'WATERMARK';

// A picture fill with the watermark look: the picture faded by 밝기/대비 (효과 = 워터마크).
export const watermarkImage = (img, extra = {}) => ({ ...img, effect: 'REAL_PIC', bright: WATERMARK.bright, contrast: WATERMARK.contrast, ...extra });

// The rows of the 배경 그림 tab. `pic` is the picture of the fill now ({src, mode, bright, contrast, effect, dim} or null).
// `read(dlg)` gives the picture to use (or null for none) after the user's choices.
export function pictureFillPanel(editor, pic) {
  const state = { pic: pic ? { ...pic } : null };
  const effectNow = !pic ? 'REAL_PIC' : isWatermark(pic) ? WATERMARK_CHOICE : pic.effect || 'REAL_PIC';
  const effects = [...EFFECT_NAMES.slice(0, 3), [WATERMARK_CHOICE, '워터마크 효과']];
  if (pic?.effect === 'PATTERN8x8') effects.push(['PATTERN8x8', '8x8 패턴']);
  const name = h('span', { id: 'pb-pic-name', class: 'hint', text: pic ? '문서의 그림' : '그림 없음' });
  const file = h('input', { id: 'pb-pic-file', type: 'file', accept: 'image/png,image/jpeg,image/gif,image/bmp' });
  const rows = [
    row('배경 그림', file, name),
    row('', h('label', { class: 'inline' }, h('input', { id: 'pb-pic-none', type: 'checkbox', checked: !pic }), ' 그림 없음')),
    row('채우기', select('pb-pic-mode', FILL_MODES, pic?.mode || 'CENTER')),
    row('그림 효과', select('pb-pic-effect', effects, effectNow)),
    row('밝기 (%)', number('pb-pic-bright', pic?.bright ?? 0, { min: -100, max: 100 }),
      h('label', { class: 'inline' }, '대비 (%)', number('pb-pic-contrast', pic?.contrast ?? 0, { min: -100, max: 100 }))),
  ];
  const wire = dlg => {
    const q = id => dlg.querySelector(`#${id}`);
    const sync = () => {
      const none = q('pb-pic-none').checked;
      for (const id of ['pb-pic-mode', 'pb-pic-effect', 'pb-pic-bright', 'pb-pic-contrast']) q(id).disabled = none || !state.pic;
    };
    q('pb-pic-effect').addEventListener('change', () => {
      if (q('pb-pic-effect').value === WATERMARK_CHOICE) {
        q('pb-pic-bright').value = String(WATERMARK.bright);
        q('pb-pic-contrast').value = String(WATERMARK.contrast);
      }
    });
    q('pb-pic-none').addEventListener('change', sync);
    q('pb-pic-file').addEventListener('change', async () => {
      const f = q('pb-pic-file').files?.[0];
      if (!f) return;
      try {
        const info = await editor.uploadImage(f);
        state.pic = { ...(state.pic || { mode: 'CENTER', bright: 0, contrast: 0, effect: 'REAL_PIC' }), src: info.id, dim: [info.width, info.height] };
        q('pb-pic-none').checked = false;
        q('pb-pic-name').textContent = f.name;
        sync();
      } catch (err) {
        q('pb-pic-name').textContent = `올릴 수 없습니다: ${err.message}`;
      }
    });
    sync();
  };
  const read = dlg => {
    const q = id => dlg.querySelector(`#${id}`);
    if (q('pb-pic-none').checked || !state.pic) return null;
    const sel = q('pb-pic-effect').value;
    const clamp = v => Math.max(-100, Math.min(100, Math.round(Number(v) || 0)));
    return { ...state.pic, mode: q('pb-pic-mode').value, effect: sel === WATERMARK_CHOICE ? 'REAL_PIC' : sel,
      bright: clamp(q('pb-pic-bright').value), contrast: clamp(q('pb-pic-contrast').value) };
  };
  // show another picture (the entry for 홀수쪽/짝수쪽)
  const show = (dlg, next) => {
    const q = id => dlg.querySelector(`#${id}`);
    state.pic = next ? { ...next } : null;
    q('pb-pic-none').checked = !next;
    q('pb-pic-name').textContent = next ? '문서의 그림' : '그림 없음';
    q('pb-pic-mode').value = next?.mode || 'CENTER';
    q('pb-pic-effect').value = !next ? 'REAL_PIC' : isWatermark(next) ? WATERMARK_CHOICE : next.effect || 'REAL_PIC';
    q('pb-pic-bright').value = String(next?.bright ?? 0);
    q('pb-pic-contrast').value = String(next?.contrast ?? 0);
    for (const id of ['pb-pic-mode', 'pb-pic-effect', 'pb-pic-bright', 'pb-pic-contrast']) q(id).disabled = !next;
  };
  return { rows, wire, read, show, state };
}

export const sameImage = (a, b) => (!a && !b) || (!!a && !!b && a.src === b.src && a.mode === b.mode && (a.bright || 0) === (b.bright || 0) &&
  (a.contrast || 0) === (b.contrast || 0) && (a.effect || 'REAL_PIC') === (b.effect || 'REAL_PIC'));

// -------------------------------------------------------- page border --

export const APPLY_TO = [['BOTH', '양쪽'], ['ODD', '홀수쪽'], ['EVEN', '짝수쪽']];
const DEFAULT_ENTRY = { textBorder: 'PAPER', headerInside: false, footerInside: false, fillArea: 'PAPER', offset: [1417, 1417, 1417, 1417] };
const used = (doc, e) => {
  const bf = e && doc.borderFills[e.borderFill];
  return !!bf && (bf.fill || bf.gradient || bf.image || ['left', 'right', 'top', 'bottom'].some(k => bf.sides?.[k]?.type !== 'NONE'));
};

// The entry that draws for pages of `which` (BOTH/ODD/EVEN) in section `sec`, or null.
export function effectiveEntry(doc, sec, which) {
  const pb = sec.pageBorder;
  if (!pb) return null;
  if (which !== 'BOTH' && used(doc, pb[which])) return pb[which];
  return pb.BOTH || pb[which] || null;
}

// The first paragraph's 감추기 control that hides border and background of the first page.
const hidingOf = sec => sec.paragraphs[0].items.find(it => !('t' in it) && it.kind === 'pageHiding');

export function firstPageShown(sec) {
  const hide = hidingOf(sec)?.hide;
  return !(hide && hide.border && hide.fill);
}

// `sec` with the first page's border/background hidden (or shown again): a new/changed pageHiding control at the
// start of the section's first paragraph (an existing control is replaced, as the file's own cannot change).
function withFirstPage(sec, show) {
  if (firstPageShown(sec) === show) return sec;
  const p = sec.paragraphs[0];
  const at = p.items.findIndex(it => !('t' in it) && it.kind === 'pageHiding');
  const cur = at >= 0 ? p.items[at] : null;
  const hide = { header: false, footer: false, masterPage: false, border: false, fill: false, pageNum: false, ...(cur?.hide || {}) };
  hide.border = !show;
  hide.fill = !show;
  const tmp = M.newTmp();
  const item = { tmp, c: `~${tmp}`, cs: cur?.cs ?? p.ecs ?? 0, kind: 'pageHiding', hide };
  const items = p.items.slice();
  if (cur && !Object.values(hide).some(Boolean)) items.splice(at, 1);
  else if (cur) items[at] = item;
  else {
    let k = 0;
    while (k < items.length && !('t' in items[k]) && ['secd', 'cold'].includes(items[k].kind)) k += 1;
    items.splice(k, 0, item);
  }
  return { ...sec, paragraphs: [{ ...p, items }, ...sec.paragraphs.slice(1)] };
}

export const pageBorderMethods = {
  // Set the page border of pages `which` of the caret's section (or every section) from `entry` (a pageBorder
  // entry); `show` false hides border and background on the first page (sections' first paragraph).
  setPageBorder(which, entry, { all = false, showFirst = null } = {}) {
    const si = this.pageSection();
    const none = this.borderFillWith(Number(Object.keys(this.doc.borderFills)[0]) || 1, {
      sides: { left: NONE_SIDE, right: NONE_SIDE, top: NONE_SIDE, bottom: NONE_SIDE }, fill: null });
    const sections = this.doc.sections.map((s, i) => {
      if (!all && i !== si) return s;
      const pb = { ...s.pageBorder };
      for (const key of ['BOTH', 'EVEN', 'ODD']) if (!pb[key]) pb[key] = { ...DEFAULT_ENTRY, ...(pb.BOTH || {}), borderFill: none };
      for (const key of which === 'BOTH' ? ['BOTH', 'EVEN', 'ODD'] : [which]) pb[key] = { ...entry, offset: [...entry.offset] };
      let out = { ...s, pageBorder: pb };
      if (showFirst !== null) out = withFirstPage(out, showFirst);
      return out;
    });
    this.commit({ ...this.doc, sections }, this.sel);
    return true;
  },
};

export function installBorders(Editor) {
  Object.assign(Editor.prototype, pageBorderMethods);
}

export function openPageBorderDialog(editor) {
  const si = editor.pageSection();
  const sec = editor.doc.sections[si];
  const first = effectiveEntry(editor.doc, sec, 'BOTH') || { ...DEFAULT_ENTRY, borderFill: 0 };
  const initFor = e => initialBorder(editor.doc, e.borderFill);
  const panel = borderPanel('pb', initFor(first));
  const o = first.offset;
  const rows1 = [
    row('적용 쪽', select('pb-apply', APPLY_TO, 'BOTH')),
    row('첫 쪽', h('label', { class: 'inline' }, h('input', { id: 'pb-first', type: 'checkbox', checked: firstPageShown(sec) }), ' 첫 쪽에도 그리기')),
    ...panel.rows,
  ];
  const rows2 = [
    row('위치 기준', select('pb-pos', [['PAPER', '종이'], ['CONTENT', '본문']], first.textBorder)),
    row('머리말/꼬리말', h('span', { class: 'checks' },
      h('label', { class: 'inline' }, h('input', { id: 'pb-header', type: 'checkbox', checked: first.headerInside }), ' 머리말 포함'),
      h('label', { class: 'inline' }, h('input', { id: 'pb-footer', type: 'checkbox', checked: first.footerInside }), ' 꼬리말 포함'))),
    row(U.tr('간격 왼쪽 (mm)'), number('pb-off-left', mm(o[0]), { min: 0, max: U.fromMm(200), step: U.step() })),
    row(U.tr('간격 오른쪽 (mm)'), number('pb-off-right', mm(o[1]), { min: 0, max: U.fromMm(200), step: U.step() })),
    row(U.tr('간격 위쪽 (mm)'), number('pb-off-top', mm(o[2]), { min: 0, max: U.fromMm(200), step: U.step() })),
    row(U.tr('간격 아래쪽 (mm)'), number('pb-off-bottom', mm(o[3]), { min: 0, max: U.fromMm(200), step: U.step() })),
    row('채울 영역', select('pb-area', [['PAPER', '종이'], ['PAGE', '쪽'], ['BORDER', '테두리']], first.fillArea)),
    row('적용 범위', select('pb-scope', [['section', `현재 구역 (${si + 1}구역)`], ['all', '문서 전체']], 'section')),
  ];
  let shown = first;
  let init = initFor(first);
  const imageOf = e => editor.doc.borderFills[e.borderFill]?.image || null;
  const pictures = pictureFillPanel(editor, imageOf(first));
  const dlg = open(editor, {
    id: 'pageborder-dialog', title: '쪽 테두리/배경', okLabel: '설정',
    tabs: [['테두리/배경', rows1], ['위치', rows2], ['배경 그림', pictures.rows]],
    onApply: d => {
      const q = id => d.querySelector(`#${id}`);
      const which = q('pb-apply').value;
      const value = readBorder(d, 'pb');
      const off = ['left', 'right', 'top', 'bottom'].map((k, i) => {
        const v = Number(q(`pb-off-${k}`).value);
        return mm(shown.offset[i]) === v ? shown.offset[i] : toUnits(v);
      });
      if (off.some(v => !Number.isFinite(v) || v < 0 || v > 60000)) return '간격은 0에서 200 mm 사이여야 합니다.';
      const image = pictures.read(d);
      value.image = image;
      const bf = sameBorder(value, init) && sameImage(image, imageOf(shown)) && editor.doc.borderFills[shown.borderFill] ? shown.borderFill
        : borderFillFor(editor, shown.borderFill, value);
      const entry = { borderFill: bf, textBorder: q('pb-pos').value, headerInside: q('pb-header').checked,
        footerInside: q('pb-footer').checked, fillArea: q('pb-area').value, offset: off };
      editor.setPageBorder(which, entry, { all: q('pb-scope').value === 'all', showFirst: q('pb-first').checked });
      return null;
    },
  });
  panel.wire(dlg);
  pictures.wire(dlg);
  // choosing 홀수쪽/짝수쪽 shows what those pages have now
  dlg.querySelector('#pb-apply').addEventListener('change', e => {
    const q = id => dlg.querySelector(`#${id}`);
    shown = effectiveEntry(editor.doc, sec, e.target.value) || shown;
    init = initFor(shown);
    pictures.show(dlg, imageOf(shown));
    for (const [k] of SIDE_LABELS) {
      q(`pb-${k}-type`).value = init.sides[k].type;
      q(`pb-${k}-width`).value = String(init.sides[k].width);
      q(`pb-${k}-color`).value = init.sides[k].color.toLowerCase();
    }
    q('pb-fill').value = (init.fill || '#ffff99').toLowerCase();
    q('pb-fill-none').checked = !init.fill;
    q('pb-pos').value = shown.textBorder;
    q('pb-header').checked = shown.headerInside;
    q('pb-footer').checked = shown.footerInside;
    q('pb-area').value = shown.fillArea;
    ['left', 'right', 'top', 'bottom'].forEach((k, i) => { q(`pb-off-${k}`).value = String(mm(shown.offset[i])); });
  });
  return dlg;
}

// ------------------------------------------------------------ 워터마크 --
//
// 쪽 > 워터마크…: a picture chosen from a file becomes the background picture of the pages (쪽 테두리/배경 > 배경 그림),
// centred, with the watermark look (밝기 70, 대비 -70). It keeps the border lines and background colour the page has.

const WATERMARK_AREA = 'PAPER';

export function hasWatermark(editor) {
  const sec = editor.doc.sections[editor.pageSection()];
  const e = sec && effectiveEntry(editor.doc, sec, 'BOTH');
  return !!(e && editor.doc.borderFills[e.borderFill]?.image);
}

// Make `info` ({id, width, height}: an uploaded image) the page watermark of the caret's section.
export function setWatermark(editor, info) {
  const sec = editor.doc.sections[editor.pageSection()];
  const first = effectiveEntry(editor.doc, sec, 'BOTH') || { ...DEFAULT_ENTRY, borderFill: Number(Object.keys(editor.doc.borderFills)[0]) || 1 };
  const image = watermarkImage({ src: info.id, mode: 'CENTER', dim: [info.width, info.height] });
  const bf = editor.borderFillWith(first.borderFill, { image });
  editor.setPageBorder('BOTH', { ...first, borderFill: bf, fillArea: first.fillArea || WATERMARK_AREA, offset: [...first.offset] });
  return bf;
}

// Take the picture of the page background away (the lines and colour stay).
export function clearWatermark(editor) {
  const sec = editor.doc.sections[editor.pageSection()];
  const first = effectiveEntry(editor.doc, sec, 'BOTH');
  if (!first || !editor.doc.borderFills[first.borderFill]?.image) return false;
  const bf = editor.borderFillWith(first.borderFill, { image: null });
  editor.setPageBorder('BOTH', { ...first, borderFill: bf, offset: [...first.offset] });
  return true;
}

// Ask for an image file, upload it and make it the watermark.
export function openWatermark(editor, { toast = () => {} } = {}) {
  document.getElementById('wm-file')?.remove();
  const input = h('input', { id: 'wm-file', type: 'file', accept: 'image/png,image/jpeg,image/gif,image/bmp', hidden: true });
  document.body.append(input);
  input.addEventListener('change', async () => {
    const f = input.files?.[0];
    input.remove();
    if (!f) return;
    try {
      setWatermark(editor, await editor.uploadImage(f));
      toast('쪽 배경에 워터마크 그림을 넣었습니다.');
    } catch (err) {
      toast(`워터마크를 넣을 수 없습니다: ${err.message}`, 'error');
    }
  });
  input.click();
  return input;
}
