// The menu bar (파일 편집 보기 입력 서식 쪽 보안 검토 도구 표 창 도움말) with dropdown menus built from the registry.
//
// Keyboard: Alt (pressed and released alone) or F10 moves the focus to the bar; Left/Right pick a menu, Down/Enter
// open it; inside a menu Up/Down move over the enabled items, Right opens a submenu (or the next menu), Left closes
// it (or goes to the previous menu), Enter runs the item, Esc closes (a second Esc returns to the document).

import { formatShortcut } from './commands.js';
import { MENUS } from './cmd-layout.js';

export function buildMenubar({ registry, bar }) {
  bar.setAttribute('role', 'menubar');
  bar.setAttribute('aria-label', '메뉴');
  const titles = MENUS.map((m, i) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'mb-title';
    b.id = `menu-${i}`;
    b.dataset.menu = String(i);
    b.setAttribute('role', 'menuitem');
    b.setAttribute('aria-haspopup', 'true');
    b.setAttribute('aria-expanded', 'false');
    b.tabIndex = i === 0 ? 0 : -1;
    b.textContent = m.label;
    bar.append(b);
    return b;
  });

  let popup = null; // the open top-level dropdown element
  let openIndex = -1;

  const itemsOf = menu => [...menu.querySelectorAll(':scope > .mb-item:not(.disabled)')];
  const menuOf = item => item.parentElement;

  function renderItem(entry, ctx) {
    if (entry === '-') {
      const hr = document.createElement('div');
      hr.className = 'mb-sep';
      hr.setAttribute('role', 'separator');
      return hr;
    }
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'mb-item';
    const check = document.createElement('span');
    check.className = 'mb-check';
    const label = document.createElement('span');
    label.className = 'mb-label';
    const key = document.createElement('kbd');
    b.append(check, label, key);
    b.tabIndex = -1;
    if (typeof entry === 'string') {
      const c = registry.get(entry);
      if (!c) throw new Error(`menu names unknown command ${entry}`);
      b.dataset.cmd = c.id;
      label.textContent = c.menuLabel;
      key.textContent = formatShortcut(c.shortcut);
      const enabled = registry.isEnabled(c, ctx);
      const toggle = registry.isToggle(c);
      b.setAttribute('role', toggle ? 'menuitemcheckbox' : 'menuitem');
      if (toggle) {
        const on = registry.isChecked(c, ctx);
        b.setAttribute('aria-checked', String(on));
        check.textContent = on ? '✓' : '';
      } else if (c.id.startsWith('view.zoom.')) {
        // a choice among presets
        const on = registry.isChecked(c, ctx);
        b.setAttribute('role', 'menuitemradio');
        b.setAttribute('aria-checked', String(on));
        check.textContent = on ? '●' : '';
      }
      if (!enabled) { b.classList.add('disabled'); b.setAttribute('aria-disabled', 'true'); }
      b.title = c.tip && c.tip !== c.label ? c.tip : '';
      return b;
    }
    // a submenu
    b.classList.add('has-sub');
    b.setAttribute('role', 'menuitem');
    b.setAttribute('aria-haspopup', 'true');
    b.setAttribute('aria-expanded', 'false');
    label.textContent = entry.label;
    key.textContent = '▸';
    const wrap = document.createElement('div');
    wrap.className = 'mb-wrap';
    const sub = renderMenu(entry.items, ctx);
    sub.classList.add('mb-sub');
    sub.hidden = true;
    wrap.append(b, sub);
    return wrap;
  }

  function renderMenu(items, ctx) {
    const menu = document.createElement('div');
    menu.className = 'mb-menu';
    menu.setAttribute('role', 'menu');
    for (const entry of items) {
      const node = renderItem(entry, ctx);
      // submenu items are wrapped; keep every .mb-item a direct child of its menu for navigation
      if (node.classList.contains('mb-wrap')) {
        const trigger = node.querySelector(':scope > .mb-item');
        const sub = node.querySelector(':scope > .mb-sub');
        menu.append(trigger);
        trigger._sub = sub;
        menu.append(sub);
        sub.hidden = true;
      } else menu.append(node);
    }
    return menu;
  }

  function closeSub(menu) {
    for (const t of menu.querySelectorAll(':scope > .has-sub')) {
      t.setAttribute('aria-expanded', 'false');
      if (t._sub) { closeSub(t._sub); t._sub.hidden = true; }
    }
  }

  function openSub(trigger, focusFirst = false) {
    const menu = menuOf(trigger);
    closeSub(menu);
    const sub = trigger._sub;
    trigger.setAttribute('aria-expanded', 'true');
    sub.hidden = false;
    const r = trigger.getBoundingClientRect();
    const w = sub.offsetWidth;
    const left = r.right + w + 4 > window.innerWidth ? r.left - w + 2 : r.right - 2;
    sub.style.left = `${left}px`;
    sub.style.top = `${Math.max(4, Math.min(r.top - 4, window.innerHeight - sub.offsetHeight - 4))}px`;
    if (focusFirst) itemsOf(sub)[0]?.focus();
  }

  function open(index, { focusFirst = false } = {}) {
    close({ keepBar: true });
    const ctx = registry.context();
    openIndex = index;
    const title = titles[index];
    title.setAttribute('aria-expanded', 'true');
    popup = renderMenu(MENUS[index].items, ctx);
    popup.id = 'mb-popup';
    popup.setAttribute('aria-labelledby', title.id);
    document.body.append(popup);
    const r = title.getBoundingClientRect();
    popup.style.left = `${Math.max(2, Math.min(r.left, window.innerWidth - popup.offsetWidth - 4))}px`;
    popup.style.top = `${r.bottom}px`;
    for (const t of titles) t.tabIndex = t === title ? 0 : -1;
    if (focusFirst) itemsOf(popup)[0]?.focus();
  }

  function close({ keepBar = false } = {}) {
    if (popup) { popup.remove(); popup = null; }
    if (openIndex >= 0) titles[openIndex].setAttribute('aria-expanded', 'false');
    openIndex = -1;
    if (!keepBar && bar.contains(document.activeElement)) document.activeElement.blur();
  }

  function exitToEditor() {
    close();
    registry.editor?.focus();
  }

  function focusBar() {
    close();
    const t = titles.find(x => x.tabIndex === 0) || titles[0];
    t.focus();
  }

  function activate(item) {
    if (item.classList.contains('disabled')) return;
    if (item._sub) { openSub(item, true); return; }
    const id = item.dataset.cmd;
    close();
    // the command may open a dialog or move the focus itself; the registry returns it to the editor otherwise
    registry.run(id);
  }

  // ---------------------------------------------------------------- mouse
  for (const t of titles) {
    t.addEventListener('mousedown', e => e.preventDefault());
    t.addEventListener('click', () => {
      if (openIndex === Number(t.dataset.menu)) { close(); registry.editor?.focus(); } else { open(Number(t.dataset.menu)); t.focus(); }
    });
    t.addEventListener('mouseenter', () => { if (popup && openIndex !== Number(t.dataset.menu)) { open(Number(t.dataset.menu)); } });
  }
  document.addEventListener('mousedown', e => {
    if (popup && !popup.contains(e.target) && !bar.contains(e.target)) close();
  });
  document.addEventListener('mousedown', e => {
    const it = e.target.closest?.('.mb-item');
    if (it && popup?.contains(it)) e.preventDefault();
  });
  document.addEventListener('click', e => {
    const it = e.target.closest?.('.mb-item');
    if (it && popup?.contains(it)) activate(it);
  });
  document.addEventListener('mouseover', e => {
    const it = e.target.closest?.('.mb-item');
    if (!it || !popup?.contains(it)) return;
    const menu = menuOf(it);
    closeSub(menu);
    if (it._sub && !it.classList.contains('disabled')) openSub(it);
  });
  window.addEventListener('blur', () => close());

  // -------------------------------------------------------------- keyboard
  const move = (menu, dir) => {
    const list = itemsOf(menu);
    if (!list.length) return;
    const at = list.indexOf(document.activeElement);
    list[at < 0 ? (dir > 0 ? 0 : list.length - 1) : (at + dir + list.length) % list.length].focus();
  };
  const sideways = dir => {
    const to = (openIndex < 0 ? Number(document.activeElement.dataset.menu) : openIndex) + dir;
    const next = (to + titles.length) % titles.length;
    if (popup) { open(next, { focusFirst: true }); titles[next].tabIndex = 0; } else titles[next].focus();
  };

  bar.addEventListener('keydown', e => {
    const t = e.target.closest('.mb-title');
    if (!t) return;
    const i = Number(t.dataset.menu);
    if (e.key === 'ArrowRight') { e.preventDefault(); sideways(1); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); sideways(-1); }
    else if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(i, { focusFirst: true }); }
    else if (e.key === 'Escape' || e.key === 'Tab') { e.preventDefault(); exitToEditor(); }
    else if (e.key === 'Home') { e.preventDefault(); titles[0].focus(); }
    else if (e.key === 'End') { e.preventDefault(); titles[titles.length - 1].focus(); }
  });

  document.addEventListener('keydown', e => {
    if (!popup || !popup.contains(e.target)) return;
    const item = e.target.closest('.mb-item');
    const menu = item ? menuOf(item) : popup;
    const k = e.key;
    if (k === 'ArrowDown') { e.preventDefault(); move(menu, 1); }
    else if (k === 'ArrowUp') { e.preventDefault(); move(menu, -1); }
    else if (k === 'Home') { e.preventDefault(); itemsOf(menu)[0]?.focus(); }
    else if (k === 'End') { e.preventDefault(); const l = itemsOf(menu); l[l.length - 1]?.focus(); }
    else if (k === 'ArrowRight') {
      e.preventDefault();
      if (item?._sub && !item.classList.contains('disabled')) openSub(item, true); else sideways(1);
    } else if (k === 'ArrowLeft') {
      e.preventDefault();
      if (menu.classList.contains('mb-sub')) {
        const trigger = [...popup.querySelectorAll('.has-sub')].find(t => t._sub === menu);
        closeSub(menuOf(trigger));
        trigger.focus();
      } else sideways(-1);
    } else if (k === 'Enter' || k === ' ') { e.preventDefault(); if (item) activate(item); }
    else if (k === 'Escape') {
      e.preventDefault();
      if (menu.classList.contains('mb-sub')) {
        const trigger = [...popup.querySelectorAll('.has-sub')].find(t => t._sub === menu);
        closeSub(menuOf(trigger));
        trigger.focus();
      } else {
        const t = titles[openIndex];
        close({ keepBar: true });
        t.focus();
      }
    } else if (k === 'Tab') { e.preventDefault(); exitToEditor(); }
  });

  // Alt (alone) and F10 take the focus to the bar; again they give it back to the document.
  let altClean = false;
  window.addEventListener('keydown', e => {
    if (e.key === 'Alt') { altClean = !e.repeat && !e.ctrlKey && !e.metaKey && !e.shiftKey; return; }
    altClean = false;
    if (e.key === 'F10' && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey && !document.querySelector('dialog[open]')) {
      e.preventDefault();
      if (bar.contains(document.activeElement) || popup) exitToEditor(); else focusBar();
    }
  }, true);
  window.addEventListener('keyup', e => {
    if (e.key !== 'Alt' || !altClean) return;
    altClean = false;
    if (document.querySelector('dialog[open]')) return;
    if (bar.contains(document.activeElement) || popup) exitToEditor(); else focusBar();
  }, true);
  window.addEventListener('mousedown', () => { altClean = false; }, true);

  return { open, close, focusBar, titles, get popup() { return popup; }, get openIndex() { return openIndex; } };
}
