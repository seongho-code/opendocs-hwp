// 눈금자: a ruler above the pages for the paragraph at the caret.
//
// Zero is the left edge of the text area (the column or cell the paragraph is in). The markers are
//   first   ▼ where the first line starts (left margin + the 들여쓰기 part of the indent),
//   left    ▲ where the later lines start (left margin + the 내어쓰기 part); dragging it moves the whole paragraph,
//   right   ▲ the right margin,
//   tab     one per tab stop of the paragraph's tab definition (the letter shows the kind).
// Dragging a marker changes the paragraph (one undo step on release); a click on the empty ruler adds a left tab stop;
// dragging a tab stop off the ruler (up or down) removes it; double-clicking one opens 탭 설정.
// See docs/editor-notes.md for how the marker positions map to the paragraph shape's left/right/indent.

import { lineFor } from './layout.js';
import { openTabDialog } from './tabdlg.js';

const NS = 'http://www.w3.org/2000/svg';
const MM = 7200 / 25.4;
const HEIGHT = 26;
const SNAP = 100; // HWPUNIT (1 pt)
const TAB_LETTER = { LEFT: 'L', RIGHT: 'R', CENTER: 'C', DECIMAL: 'D' };

const el = (tag, attrs = {}, text) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
};

export function setupRuler(editor, root) {
  const svg = el('svg', { id: 'ruler-svg', width: '100%', height: String(HEIGHT) });
  root.append(svg);
  let geo = null; // geometry of what is drawn: {x0 (px), s (px per unit), width (units), ps, first, rest}
  let drag = null;

  const geometry = () => {
    const rec = lineFor(editor.layout, editor.sel.focus);
    if (!rec || rec.vert) return null; // (the ruler measures horizontal lines)
    const pageEl = editor.pageEls[rec.pageIndex];
    if (!pageEl) return null;
    const ps = rec.L.ps;
    const rr = root.getBoundingClientRect();
    const pr = pageEl.getBoundingClientRect();
    const s = editor.scale();
    return {
      x0: pr.left - rr.left + rec.x * s, s, width: rec.L.width, ps,
      first: ps.left + Math.max(ps.indent, 0), rest: ps.left + Math.max(-ps.indent, 0),
      page: { x: pr.left - rr.left, w: pr.width },
    };
  };

  const clampUnits = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
  const snap = v => Math.round(v / SNAP) * SNAP;
  const toUnits = (g, clientX) => (clientX - root.getBoundingClientRect().left - g.x0) / g.s;

  const marker = (role, x, kind, extra = {}) => {
    const g = el('g', { 'data-role': role, class: `mk ${kind}`, transform: `translate(${x.toFixed(1)} 0)`, ...extra });
    if (kind === 'down') g.append(el('path', { d: 'M-5 2 H5 V8 L0 13 L-5 8 Z' }));
    else if (kind === 'up') g.append(el('path', { d: `M-5 ${HEIGHT - 2} H5 V${HEIGHT - 8} L0 ${HEIGHT - 13} L-5 ${HEIGHT - 8} Z` }));
    return g;
  };

  const draw = () => {
    svg.textContent = '';
    geo = geometry();
    if (!geo) { root.dataset.empty = '1'; return; }
    delete root.dataset.empty;
    const { x0, s, width, ps } = geo;
    const W = root.clientWidth;
    svg.append(el('rect', { x: 0, y: 0, width: W, height: HEIGHT, class: 'bg' }));
    svg.append(el('rect', { x: x0, y: 3, width: width * s, height: HEIGHT - 6, class: 'text-area' }));
    const from = Math.floor(-x0 / (s * MM));
    const to = Math.ceil((W - x0) / (s * MM));
    for (let mm = from; mm <= to; mm++) {
      const x = x0 + mm * MM * s;
      const big = mm % 10 === 0;
      const mid = mm % 5 === 0;
      if (s * MM < 2.2 && !big && !mid) continue;
      const h = big ? 8 : mid ? 5 : 3;
      svg.append(el('line', { x1: x, x2: x, y1: HEIGHT / 2 - h / 2, y2: HEIGHT / 2 + h / 2, class: 'tick' }));
      if (big && mm !== 0) svg.append(el('text', { x: x + 2, y: HEIGHT / 2 - 3, class: 'num' }, String(Math.abs(mm / 10))));
    }
    // tab stops first, so the margin markers stay on top
    const def = editor.currentTabs();
    def.tabs.forEach((t, i) => {
      const x = x0 + (ps.left + t.pos) * s;
      const g = el('g', { 'data-role': 'tab', 'data-i': String(i), class: 'mk tab', transform: `translate(${x.toFixed(1)} 0)` });
      g.append(el('path', { d: `M0 ${HEIGHT - 4} V${HEIGHT - 12} H${t.type === 'RIGHT' ? -6 : t.type === 'CENTER' ? 0 : 6}`, class: 'tabmark' }));
      g.append(el('text', { x: 0, y: 11, class: 'tabletter' }, TAB_LETTER[t.type] || 'L'));
      g.append(el('rect', { x: -6, y: 0, width: 12, height: HEIGHT, fill: 'transparent' }));
      svg.append(g);
    });
    svg.append(marker('first', x0 + geo.first * s, 'down', { 'data-units': String(geo.first) }));
    svg.append(marker('left', x0 + geo.rest * s, 'up', { 'data-units': String(geo.rest) }));
    svg.append(marker('right', x0 + (width - ps.right) * s, 'up', { 'data-units': String(width - ps.right) }));
  };

  // ------------------------------------------------------------ dragging --

  const moveMarker = (g, x) => g.setAttribute('transform', `translate(${x.toFixed(1)} 0)`);

  const begin = e => {
    if (e.button !== 0 || !geo) return;
    const mk = e.target.closest('[data-role]');
    const role = mk?.dataset.role || 'track';
    if (role === 'track') {
      const u = toUnits(geo, e.clientX);
      if (u < 0 || u > geo.width) return;
    }
    drag = { role, mk, i: mk?.dataset.i === undefined ? -1 : Number(mk.dataset.i), startX: e.clientX, startY: e.clientY, moved: false, g: geo };
    e.preventDefault();
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', end);
  };

  const value = (d, clientX) => {
    const g = d.g;
    const { ps, width } = g;
    const u = snap(clampUnits(toUnits(g, clientX), 0, width));
    switch (d.role) {
      case 'first': return { first: u };
      case 'left': return { shift: u - g.rest };
      case 'right': return { right: clampUnits(width - u, 0, width) };
      default: return { pos: Math.max(u - ps.left, 0) };
    }
  };

  const move = e => {
    if (!drag) return;
    if (Math.abs(e.clientX - drag.startX) > 2 || Math.abs(e.clientY - drag.startY) > 2) drag.moved = true;
    if (!drag.moved || !drag.mk) return;
    const g = drag.g;
    const v = value(drag, e.clientX);
    if (drag.role === 'first') moveMarker(drag.mk, g.x0 + v.first * g.s);
    else if (drag.role === 'left') {
      moveMarker(drag.mk, g.x0 + (g.rest + v.shift) * g.s);
      const first = svg.querySelector('[data-role="first"]');
      if (first) moveMarker(first, g.x0 + (g.first + v.shift) * g.s);
    } else if (drag.role === 'right') moveMarker(drag.mk, g.x0 + (g.width - v.right) * g.s);
    else if (drag.role === 'tab') {
      const away = e.clientY < root.getBoundingClientRect().top - 12 || e.clientY > root.getBoundingClientRect().bottom + 12;
      drag.mk.classList.toggle('removing', away);
      moveMarker(drag.mk, g.x0 + (g.ps.left + v.pos) * g.s);
    }
  };

  const end = e => {
    window.removeEventListener('mousemove', move);
    window.removeEventListener('mouseup', end);
    const d = drag;
    drag = null;
    if (!d) return;
    const g = d.g;
    if (d.role === 'track') {
      if (d.moved) return;
      const v = value(d, e.clientX);
      const def = editor.currentTabs();
      if (v.pos <= 0 || def.tabs.some(t => t.pos === v.pos)) return;
      editor.setTabs({ ...def, tabs: [...def.tabs, { pos: v.pos, type: 'LEFT', leader: 'NONE' }] });
      return;
    }
    if (!d.moved) { draw(); return; }
    const v = value(d, e.clientX);
    const ps = g.ps;
    if (d.role === 'first') {
      // the later lines stay where they are: left margin = the smaller of the two starts, indent = their difference
      const left = Math.min(v.first, g.rest);
      editor.setPara({ left, indent: v.first - g.rest });
    } else if (d.role === 'left') {
      editor.setPara({ left: Math.max(ps.left + v.shift, 0) });
    } else if (d.role === 'right') {
      editor.setPara({ right: v.right });
    } else if (d.role === 'tab') {
      const rr = root.getBoundingClientRect();
      const def = editor.currentTabs();
      const away = e.clientY < rr.top - 12 || e.clientY > rr.bottom + 12;
      const tabs = def.tabs.map((t, i) => (i === d.i ? { ...t, pos: v.pos } : t)).filter((t, i) => !(away && i === d.i));
      if (new Set(tabs.map(t => t.pos)).size !== tabs.length) { draw(); return; }
      editor.setTabs({ ...def, tabs });
    }
  };

  svg.addEventListener('mousedown', begin);
  svg.addEventListener('dblclick', e => {
    if (e.target.closest('[data-role="tab"]')) openTabDialog(editor, { def: editor.currentTabs() });
  });

  // keeps the ruler in step with the pages: scrolling, zoom, caret moves
  const refresh = () => { if (!root.hidden && !drag) draw(); };
  editor.scroller.addEventListener('scroll', refresh);
  window.addEventListener('resize', refresh);

  const show = on => {
    root.hidden = !on;
    if (on) draw();
  };
  return { refresh, show, draw: () => draw(), get geometry() { return geo; } };
}
