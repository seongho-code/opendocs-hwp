// The picture part of the 개체(그림) 속성 dialog: 그림 탭 (효과, 밝기, 대비, 투명도) and 그림 효과 (그림자, 반사, 네온,
// 부드러운 가장자리). `pictureRows(editor, item, rows)` adds the rows and returns {read(q)}, which gives the patch
// {pic: {...changed fields}} for `editor.setObject` (patchItem copies them onto the item; see app/picfx.py).
// Only what the user changed is in the patch, and a changed effect keeps the values of its fields that were not touched.

import { h, select, number, row } from './dlgkit.js';
import { EFFECT_NAMES, FX_DEFAULTS, WATERMARK, isWatermark } from './picfx.js';

const PT = 100; // HWPUNIT per point
const pct = v => Math.round((Number(v) || 0) * 100);
const fromPct = v => Math.max(0, Math.min(1, Math.round(Number(v) || 0) / 100));
const rgbOf = c => `#${(c?.rgb || [0, 0, 0]).map(v => v.toString(16).padStart(2, '0')).join('')}`;
const hexRgb = v => [1, 3, 5].map(i => parseInt(v.slice(i, i + 2), 16));
const small = (id, value, extra = {}) => number(id, value, { step: 1, ...extra });
const field = (label, control) => h('label', { class: 'inline' }, label, control);

export const WATERMARK_VALUE = 'WATERMARK';

export function pictureRows(editor, item, rows) {
  const readable = !!item.fx; // an item without `fx` has effects the editor cannot read
  const effectNow = isWatermark(item) ? WATERMARK_VALUE : item.effect || 'REAL_PIC';
  const options = [...EFFECT_NAMES.slice(0, 3), [WATERMARK_VALUE, '워터마크']];
  if (item.effect === 'PATTERN8x8') options.push(['PATTERN8x8', '8x8 패턴']);
  const fx = item.fx || {};
  const sh = fx.shadow || FX_DEFAULTS.shadow();
  const gl = fx.glow || FX_DEFAULTS.glow();
  const se = fx.softEdge || FX_DEFAULTS.softEdge();
  const rf = fx.reflection || FX_DEFAULTS.reflection();
  const check = (id, on) => h('input', { id, type: 'checkbox', checked: on, disabled: !readable });
  const added = [
    row('그림 효과', select('od-pic-effect', options, effectNow)),
    row('밝기 (%)', small('od-pic-bright', item.bright ?? 0, { min: -100, max: 100 }), field('대비 (%)', small('od-pic-contrast', item.contrast ?? 0, { min: -100, max: 100 }))),
    row('투명도 (%)', small('od-pic-alpha', item.alpha ?? 0, { min: 0, max: 100, disabled: item.alpha == null })),
    row('그림자', check('od-fx-shadow', !!fx.shadow), h('input', { id: 'od-fx-shadow-color', type: 'color', value: rgbOf(sh.color) }),
      field('투명도', small('od-fx-shadow-alpha', pct(sh.alpha), { min: 0, max: 100 })),
      field('흐림 (pt)', small('od-fx-shadow-radius', sh.radius / PT, { min: 0, max: 100 })),
      field('방향 (도)', small('od-fx-shadow-direction', sh.direction, { min: -360, max: 720 })),
      field('거리 (pt)', small('od-fx-shadow-distance', sh.distance / PT, { min: 0, max: 100 }))),
    row('네온', check('od-fx-glow', !!fx.glow), h('input', { id: 'od-fx-glow-color', type: 'color', value: rgbOf(gl.color) }),
      field('투명도', small('od-fx-glow-alpha', pct(gl.alpha), { min: 0, max: 100 })),
      field('크기 (pt)', small('od-fx-glow-radius', gl.radius / PT, { min: 0, max: 100 }))),
    row('부드러운 가장자리', check('od-fx-softEdge', !!fx.softEdge), field('크기 (pt)', small('od-fx-softEdge-radius', se.radius / PT, { min: 0, max: 100 }))),
    row('반사', check('od-fx-reflection', !!fx.reflection),
      field('시작 투명도', small('od-fx-reflection-alphaStart', pct(rf.alphaStart), { min: 0, max: 100 })),
      field('끝 투명도', small('od-fx-reflection-alphaEnd', pct(rf.alphaEnd), { min: 0, max: 100 })),
      field('크기 (%)', small('od-fx-reflection-posEnd', pct(rf.posEnd), { min: 1, max: 100 })),
      field('거리 (pt)', small('od-fx-reflection-distance', rf.distance / PT, { min: 0, max: 100 }))),
  ];
  const at = rows.findIndex(r => r.querySelector?.('.zbtn'));
  rows.splice(at < 0 ? rows.length : at, 0, ...added);

  const initial = {};
  const shown = (q, id) => { initial[id] = q(id).value; };
  return {
    // called once the dialog is in the document: remember what the fields show and wire the 워터마크 choice
    wire(q) {
      for (const el of ['od-pic-bright', 'od-pic-contrast', 'od-pic-alpha']) shown(q, el);
      for (const kind of Object.keys(FX_DEFAULTS)) {
        for (const e of q('od-fx-' + kind).closest('.row').querySelectorAll('input[type=number],input[type=color]')) shown(q, e.id);
      }
      q('od-pic-effect').addEventListener('change', () => {
        if (q('od-pic-effect').value === WATERMARK_VALUE) {
          q('od-pic-bright').value = String(WATERMARK.bright);
          q('od-pic-contrast').value = String(WATERMARK.contrast);
        }
      });
      const sync = () => {
        for (const kind of Object.keys(FX_DEFAULTS)) {
          for (const e of q('od-fx-' + kind).closest('.row').querySelectorAll('input[type=number],input[type=color]')) e.disabled = !readable || !q('od-fx-' + kind).checked;
        }
      };
      q('od-fx-shadow').closest('.grid, form').addEventListener('change', sync);
      sync();
    },
    read(q) {
      const pic = {};
      const sel = q('od-pic-effect').value;
      const effect = sel === WATERMARK_VALUE ? 'REAL_PIC' : sel;
      const bright = Math.max(-100, Math.min(100, Math.round(Number(q('od-pic-bright').value) || 0)));
      const contrast = Math.max(-100, Math.min(100, Math.round(Number(q('od-pic-contrast').value) || 0)));
      if (effect !== (item.effect || 'REAL_PIC')) pic.effect = effect;
      if (bright !== (item.bright ?? 0)) pic.bright = bright;
      if (contrast !== (item.contrast ?? 0)) pic.contrast = contrast;
      if (item.alpha != null && q('od-pic-alpha').value !== initial['od-pic-alpha']) pic.alpha = Math.max(0, Math.min(100, Math.round(Number(q('od-pic-alpha').value) || 0)));
      if (readable) {
        const next = { ...fx };
        const changedField = id => q(id).value !== initial[id];
        const num = id => Number(q(id).value) || 0;
        const edit = (kind, build) => {
          const on = q('od-fx-' + kind).checked;
          if (!on) { delete next[kind]; return; }
          const base = fx[kind] || FX_DEFAULTS[kind]();
          const mine = { ...base };
          build(mine, !fx[kind]);
          next[kind] = mine;
        };
        const set = (obj, key, id, conv, force) => { if (force || changedField(id)) obj[key] = conv(num(id)); };
        edit('shadow', (o, fresh) => {
          set(o, 'alpha', 'od-fx-shadow-alpha', fromPct, fresh);
          set(o, 'radius', 'od-fx-shadow-radius', v => Math.round(v * PT), fresh);
          set(o, 'direction', 'od-fx-shadow-direction', v => v, fresh);
          set(o, 'distance', 'od-fx-shadow-distance', v => Math.round(v * PT), fresh);
          if (fresh || changedField('od-fx-shadow-color')) o.color = { rgb: hexRgb(q('od-fx-shadow-color').value), mods: [] };
        });
        edit('glow', (o, fresh) => {
          set(o, 'alpha', 'od-fx-glow-alpha', fromPct, fresh);
          set(o, 'radius', 'od-fx-glow-radius', v => Math.round(v * PT), fresh);
          if (fresh || changedField('od-fx-glow-color')) o.color = { rgb: hexRgb(q('od-fx-glow-color').value), mods: [] };
        });
        edit('softEdge', (o, fresh) => set(o, 'radius', 'od-fx-softEdge-radius', v => Math.round(v * PT), fresh));
        edit('reflection', (o, fresh) => {
          set(o, 'alphaStart', 'od-fx-reflection-alphaStart', fromPct, fresh);
          set(o, 'alphaEnd', 'od-fx-reflection-alphaEnd', fromPct, fresh);
          set(o, 'posEnd', 'od-fx-reflection-posEnd', fromPct, fresh);
          set(o, 'distance', 'od-fx-reflection-distance', v => Math.round(v * PT), fresh);
        });
        if (JSON.stringify(next) !== JSON.stringify(fx)) pic.fx = next;
      }
      return Object.keys(pic).length ? { pic } : {};
    },
  };
}
