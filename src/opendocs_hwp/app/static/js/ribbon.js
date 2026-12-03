// The tabbed ribbon and the compact format row, built from the layout (cmd-layout.js) and the registry.
//
// Tabs: 기본 / 입력 / 서식 / 쪽 / 검토 / 보기 plus the contextual 표 and 그리기/개체 tabs, which show only while the
// caret is in a table / an object is selected (like 한글's 표 레이아웃 and 도형 tabs). Groups that do not fit the
// width collapse into a dropdown button instead of wrapping into more rows.

import { ICONS, GLYPHS } from './icons.js';
import { RIBBON_TABS, FORMAT_ROW } from './cmd-layout.js';

// The predicates of the contextual tabs, evaluated on every registry refresh.
export const CONTEXTS = {
  table: ctx => !!ctx.ts?.inTable,
  master: ctx => !!ctx.editor.masterEdit,
  object: ctx => !!(ctx.editor.selectedPicture?.() || ctx.editor.selectedObject?.() || ctx.editor.groupState?.()),
};

const el = (tag, props = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'class') e.className = v;
    else if (k === 'text') e.textContent = v;
    else if (k === 'html') e.innerHTML = v;
    else e.setAttribute(k, v);
  }
  e.append(...kids);
  return e;
};

function iconHtml(c) {
  const glyph = GLYPHS[c.el];
  if (c.icon) return `<svg viewBox="0 0 20 20">${c.icon}</svg>`;
  if (ICONS[c.el]) return `<svg viewBox="0 0 20 20">${ICONS[c.el]}</svg>`;
  return glyph || '';
}

export function buildRibbon({ registry, ribbon, formatRow }) {
  const seen = new Set(); // commands already placed: a second button of the same command has no element id
  const buttons = []; // every command button, for mirroring the state onto the duplicates

  function makeButton(c, { compact = false } = {}) {
    const dup = seen.has(c.id);
    seen.add(c.id);
    const b = el('button', { type: 'button', class: compact ? `fmt${c.cls ? ` ${c.cls}` : ''}` : 'rb-btn', 'data-cmd': c.id });
    if (!dup) b.id = c.el;
    else b.classList.add('dup');
    b.title = registry.tooltip(c);
    const icon = iconHtml(c);
    b.innerHTML = compact ? icon || c.label : `${icon}<span>${c.label}</span>`;
    if (c.toggle || c.checked) b.setAttribute('aria-pressed', c.pressed ? 'true' : 'false');
    b.addEventListener('mousedown', e => e.preventDefault());
    // a command with its own run is wired here; the others belong to the module that owns the element
    if (c.run) b.addEventListener('click', () => registry.run(c));
    else if (dup) b.addEventListener('click', () => registry.elOf(c)?.click());
    buttons.push({ c, b, dup });
    return b;
  }

  function fillItems(parent, items, opts) {
    for (const it of items) {
      if (typeof it === 'string') {
        const c = registry.get(it);
        if (!c) throw new Error(`layout names unknown command ${it}`);
        parent.append(makeButton(c, opts));
      } else {
        const tpl = el('template', { html: it.html });
        parent.append(tpl.content);
      }
    }
  }

  // ------------------------------------------------------------------ ribbon
  const tabs = el('div', { class: 'rb-tabs', role: 'tablist', 'aria-label': '리본 탭' });
  const panels = el('div', { class: 'rb-panels' });
  const tabEls = new Map();
  const panelEls = new Map();
  for (const tab of RIBBON_TABS) {
    const t = el('button', { type: 'button', role: 'tab', id: `rbtab-${tab.id}`, class: `rb-tab${tab.context ? ' context' : ''}`,
      'data-tab': tab.id, 'aria-controls': `rb-${tab.id}`, 'aria-selected': 'false', tabindex: '-1', text: tab.label });
    if (tab.context) t.hidden = true;
    t.addEventListener('mousedown', e => e.preventDefault());
    t.addEventListener('click', () => api.select(tab.id));
    tabs.append(t);
    tabEls.set(tab.id, t);
    const panel = el('div', { class: 'rb-panel', role: 'tabpanel', id: `rb-${tab.id}`, 'aria-labelledby': `rbtab-${tab.id}`, hidden: '' });
    for (const g of tab.groups) {
      const items = el('div', { class: 'rb-items' });
      fillItems(items, g.items, {});
      const firstCmd = registry.get(g.items.find(i => typeof i === 'string'));
      const dd = el('button', { type: 'button', class: 'rb-btn rb-dd', 'aria-haspopup': 'true', 'aria-expanded': 'false', title: g.label,
        html: `${firstCmd ? iconHtml(firstCmd) : ''}<span>${g.label} ▾</span>` });
      dd.addEventListener('mousedown', e => e.preventDefault());
      const group = el('div', { class: 'rb-group', role: 'group', 'aria-label': g.label }, items, el('div', { class: 'rb-label', text: g.label }), dd);
      group.dataset.count = String(items.querySelectorAll('button').length);
      panel.append(group);
    }
    panels.append(panel);
    panelEls.set(tab.id, panel);
  }
  ribbon.append(tabs, panels);

  tabs.addEventListener('keydown', e => {
    const list = [...tabs.querySelectorAll('[role=tab]:not([hidden])')];
    const at = list.indexOf(document.activeElement);
    if (at < 0) return;
    let to = null;
    if (e.key === 'ArrowRight') to = list[(at + 1) % list.length];
    else if (e.key === 'ArrowLeft') to = list[(at - 1 + list.length) % list.length];
    else if (e.key === 'Home') to = list[0];
    else if (e.key === 'End') to = list[list.length - 1];
    else if (e.key === 'Escape') { registry.editor?.focus(); return; }
    if (!to) return;
    e.preventDefault();
    api.select(to.dataset.tab);
    to.focus();
  });

  // --------------------------------------------------------------- format row
  formatRow.setAttribute('role', 'toolbar');
  for (const items of FORMAT_ROW) {
    const group = el('div', { class: 'group rb-group fr-group' });
    const box = el('div', { class: 'rb-items' });
    fillItems(box, items, { compact: true });
    const dd = el('button', { type: 'button', class: 'rb-dd', 'aria-haspopup': 'true', 'aria-expanded': 'false', title: '더 보기', text: '⋯' });
    dd.addEventListener('mousedown', e => e.preventDefault());
    group.append(box, dd);
    group.dataset.count = String(box.querySelectorAll('button, select, input').length);
    formatRow.append(group);
  }

  // --------------------------------------------------------------- collapsing
  let openGroup = null;
  function closePopup() {
    if (!openGroup) return;
    openGroup.classList.remove('open');
    openGroup.querySelector('.rb-dd')?.setAttribute('aria-expanded', 'false');
    const items = openGroup.querySelector('.rb-items');
    items.style.left = items.style.top = '';
    openGroup = null;
  }
  function togglePopup(group) {
    const was = openGroup === group;
    closePopup();
    if (was) return;
    openGroup = group;
    group.classList.add('open');
    const dd = group.querySelector('.rb-dd');
    dd.setAttribute('aria-expanded', 'true');
    const items = group.querySelector('.rb-items');
    const r = dd.getBoundingClientRect();
    items.style.top = `${r.bottom + 2}px`;
    items.style.left = `${Math.max(4, Math.min(r.left, window.innerWidth - items.offsetWidth - 4))}px`;
  }
  for (const dd of document.querySelectorAll('.rb-dd')) dd.addEventListener('click', () => togglePopup(dd.closest('.rb-group')));
  document.addEventListener('mousedown', e => { if (openGroup && !openGroup.contains(e.target)) closePopup(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && openGroup) { closePopup(); registry.editor?.focus(); } });
  // a button pressed in a popup closes it (a select or colour box inside stays open)
  document.addEventListener('click', e => { if (openGroup && e.target.closest?.('.rb-items button') && openGroup.contains(e.target)) closePopup(); });

  // Collapse the groups from the right until the row fits. `keep`: leading groups that never collapse.
  function fit(row, groups, keep = 0) {
    for (const g of groups) g.classList.remove('collapsed');
    closePopup();
    if (!row.offsetParent) return; // hidden: measured when it shows
    for (let i = groups.length - 1; i >= keep && row.scrollWidth > row.clientWidth + 1; i--) {
      if (Number(groups[i].dataset.count) > 1) groups[i].classList.add('collapsed');
    }
  }
  function fitAll() {
    const panel = panelEls.get(api.active);
    if (panel) fit(panel, [...panel.querySelectorAll(':scope > .rb-group')]);
    fit(formatRow, [...formatRow.querySelectorAll(':scope > .rb-group')], 1);
  }
  new ResizeObserver(() => fitAll()).observe(ribbon);

  // -------------------------------------------------------------------- api
  const api = {
    active: 'home',
    tabs: tabEls,
    panels: panelEls,
    select(id) {
      const tab = tabEls.get(id);
      if (!tab || tab.hidden) return false;
      api.active = id;
      for (const [k, t] of tabEls) {
        t.setAttribute('aria-selected', String(k === id));
        t.tabIndex = k === id ? 0 : -1;
        panelEls.get(k).hidden = k !== id;
      }
      fitAll();
      return true;
    },
    // from registry.refresh: contextual tabs and the state of duplicate buttons
    refresh(ctx) {
      for (const tab of RIBBON_TABS) {
        if (!tab.context) continue;
        const show = !!CONTEXTS[tab.context]?.(ctx);
        const t = tabEls.get(tab.id);
        if (t.hidden === !show) continue;
        t.hidden = !show;
        if (!show && api.active === tab.id) api.select('home');
      }
      for (const { c, b, dup } of buttons) {
        if (!dup) continue;
        b.disabled = !registry.isEnabled(c, ctx);
        if (c.toggle || c.checked) b.setAttribute('aria-pressed', String(registry.isChecked(c, ctx)));
      }
    },
    fit: fitAll,
  };
  registry.onRefresh(ctx => api.refresh(ctx));
  api.select('home');
  return api;
}
