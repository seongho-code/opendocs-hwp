// 보기: zoom presets (쪽 맞춤, 폭 맞춤, 두 쪽, 여러 쪽), Ctrl+wheel zoom, 쪽 윤곽, full-screen reading mode.

const PX_PER_HWPUNIT = 96 / 7200;
const GAP = 18; // px between pages (style.css .pages gap)
const PAD = 24; // px around the pages
export const MIN_ZOOM = 0.25;
export const MAX_ZOOM = 4;

const clamp = z => Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, z));

// Editor additions: the page outline (한글's 쪽 윤곽). With the outline off every page is cut to its body area
// (header, footer and margins are hidden) and the gap between pages shrinks to a dashed line.
export function installView(Editor) {
  const syncPages = Editor.prototype.syncPages;
  Editor.prototype.syncPages = function syncPagesWithOutline() {
    syncPages.call(this);
    this.applyOutline();
  };
  Object.assign(Editor.prototype, {
    pageOutline: true,

    applyOutline() {
      const off = this.pageOutline === false;
      this.pagesEl.classList.toggle('no-outline', off);
      const s = this.scale();
      this.layout.pages.forEach((page, i) => {
        const el = this.pageEls[i];
        if (!el) return;
        if (!off) {
          if (el.style.clipPath) { el.style.clipPath = ''; el.style.margin = ''; el.style.removeProperty('--ct'); }
          delete el.dataset.crop;
          return;
        }
        const body = page.g.body;
        const pad = 6;
        const t = Math.max(body.y * s - pad, 0);
        const l = Math.max(body.x * s - pad, 0);
        const b = Math.max((page.height - body.y - body.h) * s - pad, 0);
        const r = Math.max((page.width - body.x - body.w) * s - pad, 0);
        const key = [t, l, b, r].map(v => v.toFixed(1)).join(',');
        if (el.dataset.crop === key) return;
        el.dataset.crop = key;
        el.style.clipPath = `inset(${t}px ${r}px ${b}px ${l}px)`;
        el.style.margin = `${-t}px ${-r}px ${-b}px ${-l}px`;
        el.style.setProperty('--ct', `${t}px`);
      });
    },

    // 보기 options that are drawn on the screen only and never printed or saved (js/prefs.js keeps them):
    // 문단 부호 (¶ and ↵), 투명 선 (borders a table does not have, drawn thin and dotted), 격자 (a drawing grid) and
    // 격자 맞춤. `redraw` draws the pages again (the first two are part of the page drawing).
    setViewOptions(opts, { redraw = true } = {}) {
      this.viewOpts = { ...this.viewOpts, ...opts };
      const o = this.viewOpts;
      this.viewKey = `v${o.paraMarks ? 1 : 0}${o.transparent ? 1 : 0}`;
      if (!this.layout) return;
      if (redraw) {
        for (const el of this.pageEls) el.__drawn = null;
        this.paintPages?.();
      }
      this.paintSelection?.();
    },

    // The grid of page `i` (an overlay, so a printed or exported page never has it).
    gridOverlay(i) {
      const o = this.viewOpts;
      const page = this.layout?.pages[i];
      if (!o?.grid || !page || !(o.gridSize > 0)) return '';
      const n = o.gridSize;
      const big = n * 5;
      return `<defs><pattern id="grid-s${i}" width="${n}" height="${n}" patternUnits="userSpaceOnUse"><path d="M${n} 0H0V${n}" fill="none" stroke="#8aa4d8" stroke-width="6" opacity="0.55"/></pattern>` +
        `<pattern id="grid-b${i}" width="${big}" height="${big}" patternUnits="userSpaceOnUse"><path d="M${big} 0H0V${big}" fill="none" stroke="#5b7fc9" stroke-width="10" opacity="0.6"/></pattern></defs>` +
        `<g class="grid" pointer-events="none"><path d="M0 0H${page.width}V${page.height}H0z" fill="url(#grid-s${i})"/>` +
        `<path d="M0 0H${page.width}V${page.height}H0z" fill="url(#grid-b${i})"/></g>`; // (paths: the overlay colours its rects)
    },

    // A page coordinate moved to the nearest grid line when 격자 is on and 격자 맞춤 is chosen.
    snapGrid(v) {
      const o = this.viewOpts;
      return o?.grid && o.snap && o.gridSize > 0 ? Math.round(v / o.gridSize) * o.gridSize : v;
    },

    setPageOutline(on) {
      this.pageOutline = on;
      for (const el of this.pageEls) delete el.dataset.crop;
      this.applyOutline();
      this.paintSelection();
    },
  });
}

export function setupViewUi({ editor, $, toast }) {
  const select = $('#zoom');
  const workspace = $('#workspace');
  const state = { mode: '100', spread: false, reading: false };

  const pageSize = () => {
    const pages = editor.layout?.pages || [];
    const w = Math.max(...pages.map(p => p.width), 1) * PX_PER_HWPUNIT;
    const hgt = Math.max(...pages.map(p => p.height), 1) * PX_PER_HWPUNIT;
    return { w, h: hgt };
  };

  const avail = () => {
    const sc = editor.split?.view()?.scroller || workspace; // (the focused pane of 창 나누기)
    const w = sc.clientWidth - 2 * PAD;
    const hgt = sc.clientHeight - 2 * PAD;
    return { w: Math.max(w, 100), h: Math.max(hgt, 100) };
  };

  function setSpread(on) {
    state.spread = on;
    editor.pagesEl.classList.toggle('spread', on);
  }

  function showZoom() {
    const known = ['50', '75', '100', '125', '150', '200'];
    const pct = Math.round(editor.activeZoom() * 100);
    const custom = select.querySelector('option[value="custom"]');
    const second = !!editor.split?.view();
    if (!second && ['fit', 'page', 'two', 'multi'].includes(state.mode)) select.value = state.mode;
    else if (second && ['fit', 'page'].includes(editor.split.zoomMode)) select.value = editor.split.zoomMode;
    else if (known.includes(String(pct))) { select.value = String(pct); custom.hidden = true; }
    else { custom.textContent = `${pct}%`; custom.hidden = false; select.value = 'custom'; }
  }

  // Apply a mode: a percentage ("125"), 'fit' (폭 맞춤), 'page' (쪽 맞춤), 'two' (두 쪽) or 'multi' (여러 쪽).
  // `primary`: the first pane even when the second one has the focus (a resize refits the first pane's own mode).
  function setMode(mode, { primary = false } = {}) {
    if (!editor.layout) return;
    const second = !primary && !!editor.split?.view(); // the focused pane of 창 나누기 is the second one: only its zoom changes
    if (!second) state.mode = mode;
    const size = pageSize();
    const a = primary ? { w: Math.max(workspace.clientWidth - 2 * PAD, 100), h: Math.max(workspace.clientHeight - 2 * PAD, 100) } : avail();
    if (!second) setSpread(mode === 'two' || mode === 'multi');
    let zoom = primary ? editor.zoom : editor.activeZoom();
    if (mode === 'fit') zoom = a.w / size.w;
    else if (mode === 'page') zoom = Math.min(a.w / size.w, a.h / size.h);
    else if (mode === 'two') zoom = Math.min((a.w - GAP) / (2 * size.w), a.h / size.h);
    else if (mode === 'multi') zoom = 0.4;
    else zoom = Number(mode) / 100;
    if (primary) editor.setPrimaryZoom(clamp(zoom));
    else editor.setZoom(clamp(zoom));
    showZoom();
  }

  const refit = () => { if (['fit', 'page', 'two'].includes(state.mode)) setMode(state.mode, { primary: true }); };

  select.addEventListener('change', e => {
    const v = e.target.value;
    if (v === 'custom') return;
    setMode(v);
    editor.focus();
  });
  let resizeTimer = 0;
  window.addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(refit, 80); });
  editor.onViewport = () => setTimeout(refit, 0); // the side pane opened or closed

  // Ctrl (⌘, or a pinch gesture) + wheel: zoom around the pointer.
  workspace.addEventListener('wheel', e => {
    if (!(e.ctrlKey || e.metaKey)) return;
    e.preventDefault();
    const before = editor.zoom;
    const after = clamp(before * Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0025)));
    if (Math.abs(after - before) < 0.001) return;
    const box = workspace.getBoundingClientRect();
    const cx = e.clientX - box.left;
    const cy = e.clientY - box.top;
    const ratio = after / before;
    const left = workspace.scrollLeft;
    const top = workspace.scrollTop;
    state.mode = String(Math.round(after * 100));
    editor.setPrimaryZoom(after);
    workspace.scrollLeft = (left + cx) * ratio - cx;
    workspace.scrollTop = (top + cy) * ratio - cy;
    showZoom();
  }, { passive: false });

  // 쪽 윤곽
  const outlineBtn = $('#vw-pageoutline');
  function setOutline(on) {
    editor.setPageOutline(on);
    outlineBtn?.setAttribute('aria-pressed', on ? 'true' : 'false');
  }
  outlineBtn?.addEventListener('mousedown', e => e.preventDefault());
  outlineBtn?.addEventListener('click', () => { setOutline(!editor.pageOutline); editor.focus(); });

  // full-screen reading mode: the tool bars go away, typing is refused, Esc leaves
  const readBtn = $('#vw-reading');
  const exitBtn = $('#reading-exit');
  const NAV_KEYS = new Set(['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'PageUp', 'PageDown', 'Home', 'End', 'Escape', 'Shift', 'Control', 'Meta', 'Alt']);
  const guardKeys = e => {
    if (!state.reading) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); setReading(false); return; }
    const mod = e.ctrlKey || e.metaKey;
    if (NAV_KEYS.has(e.key) || (mod && ['c', 'a', 'f'].includes(e.key.toLowerCase()))) return;
    e.preventDefault();
    e.stopImmediatePropagation();
  };
  const guardEdit = e => { if (state.reading) { e.preventDefault(); e.stopImmediatePropagation(); } };
  editor.input.addEventListener('keydown', guardKeys, true);
  window.addEventListener('keydown', e => { if (state.reading && e.key === 'Escape') { e.preventDefault(); setReading(false); } }, true);
  for (const type of ['beforeinput', 'paste', 'cut', 'compositionstart', 'drop']) editor.input.addEventListener(type, guardEdit, true);
  editor.pagesEl.addEventListener('drop', guardEdit, true);

  function setReading(on) {
    if (on === state.reading) return;
    state.reading = on;
    document.body.classList.toggle('reading', on);
    readBtn?.setAttribute('aria-pressed', on ? 'true' : 'false');
    editor.input.readOnly = on;
    try {
      if (on && document.documentElement.requestFullscreen && !document.fullscreenElement) {
        document.documentElement.requestFullscreen().catch(() => {});
      } else if (!on && document.fullscreenElement) {
        document.exitFullscreen().catch(() => {});
      }
    } catch (err) { /* not allowed here: the page still fills the window */ }
    setTimeout(refit, 50);
    editor.focus();
  }
  document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement && state.reading) setReading(false); });
  readBtn?.addEventListener('mousedown', e => e.preventDefault());
  readBtn?.addEventListener('click', () => setReading(!state.reading));
  exitBtn?.addEventListener('click', () => setReading(false));

  // The zoom mode of one document tab (js/doctabs.js keeps it with the tab; the zoom itself is an editor field).
  const save = () => ({ mode: state.mode, spread: state.spread });
  const restore = saved => {
    state.mode = saved?.mode || '100';
    setSpread(!!saved?.spread);
    showZoom();
  };
  const api = { setMode, setOutline, setReading, refit, state, toast, save, restore };
  editor.viewUi = api;
  return api;
}
