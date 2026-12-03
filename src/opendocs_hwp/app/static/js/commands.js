// The command registry: every action of the editor UI is one entry here. Menus (menubar.js), ribbon buttons
// (ribbon.js), the context menu (contextmenu.js), tooltips and the shortcut list all read their label, shortcut,
// enabled and pressed state from it, so a feature adds one entry instead of editing HTML.
//
// A command is
//   id         'edit.undo'      dotted id, unique
//   el         'btn-undo'       id of its button in the ribbon / format row (kept stable: tests and modules use it)
//   label      '되돌리기'        short name (ribbon button text)
//   menuLabel  '되돌리기'        longer name for menus, defaults to label (a trailing … marks a dialog)
//   tip        'xxx'            tooltip text, defaults to label
//   shortcut   'Mod+Z'          display only; Mod is ⌘ on a Mac and Ctrl elsewhere. A chord is 'Ctrl+N, M'
//   run(ctx)                    what it does; without it a click on `el` does it (a legacy module owns the handler)
//   enabled(ctx) / checked(ctx) predicates; without them the state of the button `el` is used
//   toggle     true             a pressed/unpressed button whose module sets aria-pressed itself (no `checked`)
//   icon       '<path…/>'       SVG inner markup (20x20); defaults to ICONS[el] (icons.js), else the label is shown
//   noMenu     true             not listed in any menu on purpose (a helper like the bullet shape arrow)
//   noRibbon   true             has no ribbon button (only menus use it)
//
// ctx is {editor, st, ts, app}: the editor, its status, its table state and the application hooks passed to init.
// `refresh()` runs from one place (the application's refreshStatus) after each selection or document change: it
// writes disabled / aria-pressed to the buttons of commands that have predicates and calls the refresh hooks
// (the contextual ribbon tabs).

export const isMac = /Mac|iPhone|iPad/.test(globalThis.navigator?.platform || globalThis.navigator?.userAgent || '');

// 'Mod+Shift+S' -> '⇧⌘S' (Mac) / 'Ctrl+Shift+S'. Chords ('Ctrl+N, M') and plain text are kept.
export function formatShortcut(spec) {
  if (!spec) return '';
  return spec.split(/,\s*/).map(part => {
    const keys = part.split('+');
    const key = keys.pop();
    const mods = new Set(keys);
    if (!isMac) return [...keys.map(k => (k === 'Mod' ? 'Ctrl' : k)), key].join('+');
    return `${mods.has('Ctrl') ? '⌃' : ''}${mods.has('Alt') ? '⌥' : ''}${mods.has('Shift') ? '⇧' : ''}${mods.has('Mod') ? '⌘' : ''}${key}`;
  }).join(', ');
}

export class Registry {
  constructor() {
    this.cmds = new Map();
    this.byEl = new Map();
    this.hooks = [];
    this.app = {};
    this.editor = null;
  }

  // `app` carries the editor and the hooks the commands need (see cmd-defs.js); it is ctx.app in every predicate.
  init(app) {
    this.editor = app.editor;
    this.app = app;
  }

  define(list) {
    for (const d of list) {
      if (this.cmds.has(d.id)) throw new Error(`duplicate command ${d.id}`);
      const c = { menuLabel: d.label, tip: d.label, ...d };
      // commands without a legacy button get a generated element id for their ribbon button
      c.el = d.el || `cmd-${d.id.replace(/\./g, '-')}`;
      this.cmds.set(c.id, c);
      this.byEl.set(c.el, c);
    }
  }

  get(id) { return this.cmds.get(id) || null; }
  all() { return [...this.cmds.values()]; }
  elOf(c) { return c.el ? document.getElementById(c.el) : null; }
  onRefresh(fn) { this.hooks.push(fn); }

  context(pre = null) {
    const editor = this.editor;
    if (pre && editor?.layout) return { editor, st: pre.st, ts: pre.ts, app: this.app };
    if (!editor?.layout) return { editor, st: null, ts: { inTable: false }, app: this.app };
    return { editor, st: editor.status(), ts: editor.tableState(), app: this.app };
  }

  tooltip(c) {
    const sc = formatShortcut(c.shortcut);
    return `${c.tip || c.label}${sc ? ` (${sc})` : ''}`;
  }

  // The enabled / pressed state, from the predicate when there is one, else from the button.
  isEnabled(c, ctx = null) {
    if (typeof c === 'string') c = this.get(c);
    if (c.enabled) {
      try { return !!c.enabled(ctx || this.context()); } catch (err) { return false; }
    }
    const el = this.elOf(c);
    return el ? !el.disabled : true;
  }

  isChecked(c, ctx = null) {
    if (typeof c === 'string') c = this.get(c);
    if (c.checked) {
      try { return !!c.checked(ctx || this.context()); } catch (err) { return false; }
    }
    const el = this.elOf(c);
    return el ? el.getAttribute('aria-pressed') === 'true' : false;
  }

  // Whether the command is a toggle (shows a check mark in menus).
  isToggle(c) {
    if (typeof c === 'string') c = this.get(c);
    return !!(c.checked || c.toggle);
  }

  // Run a command (from a menu, a shortcut or a button without its own handler).
  run(id) {
    const c = typeof id === 'string' ? this.get(id) : id;
    if (!c) throw new Error(`unknown command ${id}`);
    if (!this.isEnabled(c)) return false;
    let result;
    if (c.run) result = c.run(this.context());
    else this.elOf(c)?.click();
    const after = () => {
      this.refresh();
      if (!c.keepFocus && !document.querySelector('dialog[open]')) this.editor?.focus();
    };
    this.pending = result && typeof result.then === 'function' ? result : null; // an async command: the macro replay waits for it
    if (this.pending) result.then(after, after);
    else after();
    return true;
  }

  // `pre`: {st, ts} when the caller has them already (the application's refreshStatus)
  refresh(pre = null) {
    if (!this.editor?.layout) return;
    const ctx = this.context(pre);
    for (const c of this.cmds.values()) {
      if (!c.enabled && !c.checked) continue;
      const el = this.elOf(c);
      if (!el) continue;
      if (c.enabled) el.disabled = !this.isEnabled(c, ctx);
      if (c.checked) el.setAttribute('aria-pressed', String(this.isChecked(c, ctx)));
    }
    for (const fn of this.hooks) fn(ctx);
  }
}

export const registry = new Registry();
