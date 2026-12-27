// 맞춤법 검사 (F8), 맞춤법 도우미 (the red wavy underlines) and 맞춤법 사용자 사전. The words are checked by the server
// on this computer (POST /api/spell, opendocs_hwp/spell): nothing of a document leaves it, and the browser's own
// checker is not used. The underlines are a layer of their own on the screen's pages, so they are never printed,
// exported or saved. Whether they show and the user's words are kept in this browser's localStorage.

import * as M from './model.js';
import { itemStates } from './trackmodel.js';
import { linesOfPage, xAt } from './layout.js';
import { lineRect } from './vertical.js';
import { h, open as openDialog } from './dlgkit.js';

export const STORE_KEY = 'opendocs-hwp.spell';
export const MAX_WORDS = 5000;
const WORD = /^[가-힣]{1,40}$/;
const IDLE_MS = 500; // checking starts this long after the last change
const BATCH_TEXTS = 200;
const BATCH_CHARS = 20000;
const MAX_TEXT = 50000; // (the server's limit for one paragraph)
const CACHE_MAX = 40000;
const GAP = '\u0001'; // a control or deleted text in the flat text of a paragraph
const SUGGEST_MENU = 6;
const WAVE = 300; // one wave of the underline, in page units (HWPUNIT)

// -- what is remembered -----------------------------------------------------------------------------

export function loadConfig() {
  let raw = null;
  try { raw = JSON.parse(localStorage.getItem(STORE_KEY) || 'null'); } catch (err) { raw = null; }
  const words = raw && raw.version === 1 && Array.isArray(raw.words) ? raw.words.filter(w => typeof w === 'string' && WORD.test(w)) : [];
  return { version: 1, on: !(raw && raw.on === false), words: words.slice(0, MAX_WORDS) };
}

export function saveConfig(cfg) {
  try { localStorage.setItem(STORE_KEY, JSON.stringify(cfg)); return true; } catch (err) { return false; }
}

// The words of a text file or of the dictionary box: one or more on a line; `bad` counts what is not a 한글 word.
export function parseWords(text) {
  const all = String(text).split(/[\s,;]+/).filter(Boolean);
  const words = [...new Set(all.filter(w => WORD.test(w)))];
  return { words: words.slice(0, MAX_WORDS), bad: all.filter(w => !WORD.test(w)).length };
}

// -- the text of a paragraph ------------------------------------------------------------------------

const flatCache = new WeakMap();

// One code unit per offset: the text, with GAP for controls and for text a tracked change deleted.
export function flat(p) {
  let s = flatCache.get(p);
  if (s === undefined) {
    const states = itemStates(p);
    s = p.items.map((it, i) => ('t' in it ? (states[i].del.length ? GAP.repeat(it.t.length) : it.t) : GAP)).join('').slice(0, MAX_TEXT);
    flatCache.set(p, s);
  }
  return s;
}

const HAS_HANGUL = /[가-힣]/;

// `items` for `text` in the shapes of the characters they replace.
function shaped(text, shapes) {
  const out = [];
  [...Array(text.length).keys()].forEach(i => {
    const cs = shapes[Math.min(i, shapes.length - 1)];
    const last = out[out.length - 1];
    if (last && last.cs === cs) last.t += text[i];
    else out.push({ t: text[i], cs });
  });
  return out;
}

// `doc` with the words at `places` ([{list, para, a, b}]) replaced by `text`; the shapes of the letters stay.
export function replaceWords(doc0, places, text) {
  let doc = doc0;
  for (const m of places.slice().sort((x, y) => y.a - x.a)) { // from the back, so that earlier offsets hold
    doc = M.touchFields(doc, { list: m.list, para: m.para, off: m.a }, { list: m.list, para: m.para, off: m.b });
    const p = M.paragraphsOf(doc, m.list)[m.para];
    const shapes = M.sliceItems(p.items, m.a, m.b).flatMap(it => ('t' in it ? Array(it.t.length).fill(it.cs) : []));
    if (!shapes.length) continue;
    doc = M.withPara(doc, m.list, m.para, M.replaceInPara(p, m.a, m.b, shaped(text, shapes)));
  }
  return doc;
}

// The wavy line under [x1, x2] of a line record.
function wave(rec, x1, x2) {
  const box = lineRect(rec, x1, x2);
  const along = rec.vert ? box.h : box.w;
  const n = Math.max(1, Math.round(along / (WAVE / 2)));
  const step = along / n;
  let d = rec.vert ? `M${box.x} ${box.y}` : `M${box.x} ${box.y + box.h}`;
  for (let i = 0; i < n; i++) d += rec.vert ? `q${i % 2 ? 90 : -90} ${step / 2} 0 ${step}` : `q${step / 2} ${i % 2 ? -90 : 90} ${step} 0`;
  return `<path d="${d}"/>`;
}

export class Spell {
  constructor(editor, { call, toast = () => {} }) {
    this.editor = editor;
    this.call = call;
    this.toast = toast;
    this.cfg = loadConfig();
    this.cache = new Map(); // flat text -> [[a, b, note, fix]]
    this.ignored = new Set(); // 모두 지나가기, until the page is closed
    this.stale = new Map(); // "list#para" -> {text, found}: shown while the changed paragraph is checked again
    this.version = 0; // of what is shown: the cache, the user's words, the ignored ones
    this.drawn = new WeakMap(); // page element -> what its layer shows
    this.timer = null;
    this.busy = null;
    this.error = false;
    this.lastDoc = null;
    this.edited = null; // the caret where the last change was made: the word there is not marked yet
    this.panel = null;
  }

  get on() { return this.cfg.on; }

  install() {
    const ed = this.editor;
    const selection = ed.paintSelection.bind(ed);
    ed.paintSelection = (...args) => { selection(...args); this.watch(); this.paint(); };
    const pages = ed.paintPages.bind(ed);
    ed.paintPages = (...args) => { pages(...args); this.paint(); };
    ed.spell = this;
  }

  // After the document or the caret moved.
  watch() {
    const ed = this.editor;
    const f = ed.sel?.focus;
    if (ed.doc !== this.lastDoc) {
      this.lastDoc = ed.doc;
      this.edited = f && ed.undoStack.length ? { list: f.list, para: f.para, off: f.off } : null;
      this.schedule();
    } else if (this.edited && (!f || f.list !== this.edited.list || f.para !== this.edited.para || f.off !== this.edited.off)) {
      this.edited = null;
    }
  }

  changed() {
    this.version++;
    this.paint();
  }

  setOn(on) {
    this.cfg = { ...loadConfig(), on };
    saveConfig(this.cfg);
    this.error = false;
    this.changed();
    this.schedule(0);
  }

  setWords(words) {
    this.cfg = { ...this.cfg, words: words.slice(0, MAX_WORDS) };
    const saved = saveConfig(this.cfg);
    this.cache.clear();
    this.stale.clear();
    this.changed();
    this.schedule(0);
    return saved;
  }

  addWord(word) {
    if (!WORD.test(word)) { this.toast('한글 낱말만 사용자 사전에 넣을 수 있습니다.', 'error'); return false; }
    if (!this.cfg.words.includes(word) && this.cfg.words.length >= MAX_WORDS) { this.toast('사용자 사전이 가득 찼습니다.', 'error'); return false; }
    return this.setWords([...new Set([...this.cfg.words, word])]);
  }

  ignore(word) {
    this.ignored.add(word);
    this.changed();
  }

  // -- checking -----------------------------------------------------------------------------------

  schedule(delay = IDLE_MS) {
    clearTimeout(this.timer);
    this.timer = this.cfg.on ? setTimeout(() => this.pump(), delay) : null;
  }

  // The pages that are seen (the caret's before the browser has said which).
  pagesSeen() {
    const ed = this.editor;
    if (ed.visible.size) return [...ed.visible];
    const at = ed.layout ? ed.caretBox()?.r.pageIndex : undefined;
    return at === undefined ? [] : [at];
  }

  // The texts of the document that are not checked yet, those of the pages that are seen first.
  waiting() {
    const ed = this.editor;
    if (!ed.doc) return [];
    const texts = new Set();
    let chars = 0;
    const take = p => {
      if (texts.size >= BATCH_TEXTS || chars >= BATCH_CHARS || !p) return;
      const t = flat(p);
      if (!texts.has(t) && !this.cache.has(t) && HAS_HANGUL.test(t)) { texts.add(t); chars += t.length; }
    };
    if (ed.layout) {
      for (const i of this.pagesSeen()) {
        for (const rec of linesOfPage(ed.layout, i)) take(M.indexOf(ed.doc).lists.get(rec.list)?.paragraphs[rec.pi]);
      }
    }
    for (const { paragraphs } of M.indexOf(ed.doc).lists.values()) {
      if (texts.size >= BATCH_TEXTS || chars >= BATCH_CHARS) break;
      for (const p of paragraphs) take(p);
    }
    return [...texts];
  }

  // Asks the server about `texts`; the answers go to the cache.
  async ask(texts) {
    const words = this.cfg.words;
    const res = await this.call('POST', '/api/spell', { texts, words });
    if (words !== this.cfg.words) return; // the dictionary changed meanwhile: ask again
    if (this.cache.size > CACHE_MAX) this.cache.clear();
    texts.forEach((t, i) => this.cache.set(t, res.issues[i] || []));
    this.version++;
  }

  async pump() {
    this.timer = null;
    if (this.busy || !this.cfg.on) return;
    if (this.editor.composing) { this.schedule(); return; }
    const texts = this.waiting();
    if (!texts.length) { this.paint(); return; }
    this.busy = this.ask(texts);
    try {
      await this.busy;
      this.error = false;
    } catch (err) {
      if (!this.error) this.toast(`맞춤법을 검사하지 못했습니다: ${err.message}`, 'error');
      this.error = true;
    }
    this.busy = null;
    this.paint();
    if (!this.error && !this.timer) this.schedule(20);
  }

  // Waits until the paragraphs `paras` are checked.
  async ensure(paras) {
    let batch = [];
    let chars = 0;
    for (const p of paras) {
      const t = flat(p);
      if (this.cache.has(t) || !HAS_HANGUL.test(t) || batch.includes(t)) continue;
      if (batch.length && (batch.length >= BATCH_TEXTS || chars + t.length > BATCH_CHARS)) {
        await this.ask(batch);
        batch = [];
        chars = 0;
      }
      batch.push(t);
      chars += t.length;
    }
    if (batch.length) await this.ask(batch);
  }

  // The marked words of a paragraph: [{a, b, word, note, fix}]. `key` ("list#para") lets the marks of the text as
  // it was stay under the words that did not change while the new text is being checked.
  issues(p, key = null) {
    const text = flat(p);
    let found = this.cache.get(text);
    if (found) {
      if (key) this.stale.set(key, { text, found });
    } else {
      found = key ? this.moved(this.stale.get(key), text) : [];
    }
    return found.map(([a, b, note, fix]) => ({ a, b, word: text.slice(a, b), note, fix }))
      .filter(i => !this.ignored.has(i.word));
  }

  moved(old, text) {
    if (!old) return [];
    let same = 0;
    while (same < text.length && text[same] === old.text[same]) same++;
    const delta = text.length - old.text.length;
    return old.found.flatMap(([a, b, note, fix]) => {
      const at = b <= same ? 0 : delta;
      return a + at >= 0 && text.slice(a + at, b + at) === old.text.slice(a, b) ? [[a + at, b + at, note, fix]] : [];
    });
  }

  issueAt(pos) {
    const p = pos && M.indexOf(this.editor.doc).lists.get(pos.list)?.paragraphs[pos.para];
    if (!p) return null;
    // (with the key: a mark that is still shown while its paragraph is checked again counts)
    const hit = this.issues(p, `${pos.list}#${pos.para}`).find(i => i.a <= pos.off && pos.off <= i.b);
    return hit ? { ...hit, list: pos.list, para: pos.para } : null;
  }

  // -- underlines ---------------------------------------------------------------------------------

  layerOf(el) {
    let svg = el.querySelector(':scope > svg.spell-layer');
    if (!svg) {
      svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.setAttribute('class', 'spell-layer');
      el.insertBefore(svg, el.lastElementChild); // under the selection's layer, which stays the last one
    }
    return svg;
  }

  paint() {
    const ed = this.editor;
    if (!ed.layout || !ed.doc) return;
    const lists = M.indexOf(ed.doc).lists;
    const edit = this.edited;
    for (const i of this.pagesSeen()) {
      const el = ed.pageEls[i];
      if (!el) continue;
      const page = ed.layout.pages[i];
      const was = this.drawn.get(el);
      const stamp = [page, ed.layout, this.version, this.cfg.on, edit?.list, edit?.para, edit?.off];
      if (was && was.every((v, k) => v === stamp[k])) continue;
      this.drawn.set(el, stamp);
      let html = '';
      if (this.cfg.on && page) {
        for (const rec of linesOfPage(ed.layout, i)) {
          const p = lists.get(rec.list)?.paragraphs[rec.pi];
          if (!p) continue;
          for (const s of this.issues(p, `${rec.list}#${rec.pi}`)) {
            const a = Math.max(s.a, rec.line.start);
            const b = Math.min(s.b, rec.line.end);
            if (a >= b) continue;
            if (edit && edit.list === rec.list && edit.para === rec.pi && s.a <= edit.off && edit.off <= s.b) continue;
            html += wave(rec, xAt(rec.line, a), xAt(rec.line, b));
          }
        }
      }
      const svg = html ? this.layerOf(el) : el.querySelector(':scope > svg.spell-layer');
      if (!svg) continue;
      const box = el.lastElementChild.getAttribute('viewBox');
      if (box && svg.getAttribute('viewBox') !== box) svg.setAttribute('viewBox', box);
      if (svg.__html !== html) { svg.innerHTML = html; svg.__html = html; }
    }
  }

  // -- changing words -----------------------------------------------------------------------------

  get locked() { return !!(this.editor.readOnly || this.editor.previewing); }

  // Replaces the words at `places` as one undo step, with the caret after the last one.
  replace(places, text) {
    const ed = this.editor;
    if (this.locked || !places.length) return false;
    const byPara = new Map();
    for (const m of places) {
      const key = `${m.list}#${m.para}`;
      if (!byPara.has(key)) byPara.set(key, []);
      byPara.get(key).push(m);
    }
    let doc = ed.doc;
    for (const group of byPara.values()) doc = replaceWords(doc, group, text);
    const last = places[places.length - 1];
    const before = byPara.get(`${last.list}#${last.para}`).filter(m => m.a < last.a);
    const off = last.a + before.reduce((n, m) => n + text.length - (m.b - m.a), 0) + text.length;
    const pos = { list: last.list, para: last.para, off };
    ed.commit(doc, { anchor: pos, focus: pos });
    return true;
  }

  async suggestions(issue) {
    if (issue.fix) return [issue.fix];
    const res = await this.call('POST', '/api/spell', { suggest: issue.word, words: this.cfg.words });
    return res.suggestions;
  }

  // -- the right-click menu -----------------------------------------------------------------------

  // Before the menu opens at the caret: a promise when there is something to fetch.
  prepare() {
    this.context = null;
    const ed = this.editor;
    if (!this.cfg.on || !ed.doc || ed.cellSel) return null;
    const at = this.issueAt(ed.sel.focus);
    if (!at) return null;
    const [s, e] = M.orderedSel(ed.sel);
    if (!M.collapsed(ed.sel) && (s.list !== at.list || e.list !== at.list || s.para !== at.para || e.para !== at.para || s.off < at.a || e.off > at.b)) return null;
    return this.suggestions(at).then(list => { this.context = { at, list }; }, () => { this.context = { at, list: [] }; });
  }

  menuItems() {
    const c = this.context;
    if (!c) return [];
    const { at, list } = c;
    const out = list.slice(0, SUGGEST_MENU).map((s, i) => ({
      id: `spell-${i}`, label: s, enabled: !this.locked, run: () => this.replace([at], s),
    }));
    if (!out.length) out.push({ id: 'spell-none', label: '제안할 말 없음', enabled: false, run: () => {} });
    out.push({ id: 'spell-ignore', label: `'${at.word}' 모두 지나가기`, enabled: true, run: () => this.ignore(at.word) });
    if (WORD.test(at.word)) out.push({ id: 'spell-add', label: `'${at.word}' 사용자 사전에 추가`, enabled: true, run: () => this.addWord(at.word) });
    return out;
  }

  // -- 맞춤법 검사: the dialog that walks through the document -------------------------------------

  order() {
    const out = [];
    for (const { id, paragraphs } of M.indexOf(this.editor.doc).lists.values()) {
      paragraphs.forEach((p, para) => out.push({ list: id, para }));
    }
    return out;
  }

  paraOf(at) { return M.indexOf(this.editor.doc).lists.get(at.list)?.paragraphs[at.para]; }

  open() {
    const ed = this.editor;
    if (!ed.doc) return;
    if (!this.panel) this.build();
    this.panel.hidden = false;
    this.panel.style.top = `${Math.round(ed.scroller.getBoundingClientRect().top + 8)}px`;
    const [start] = M.orderedSel(ed.sel);
    const at = this.issueAt(start);
    // the walk: from the caret to the end, then from the top to the caret
    this.walk = { list: start.list, para: start.para, off: at ? at.a : start.off, start: { list: start.list, para: start.para, off: at ? at.a : start.off }, wrapped: false };
    this.doc = ed.doc;
    this.run(() => this.next());
  }

  close() {
    if (!this.panel || this.panel.hidden) return;
    this.panel.hidden = true;
    this.walk = null;
    this.current = null;
    this.editor.focus();
  }

  get isOpen() { return !!this.panel && !this.panel.hidden; }

  // One step of the dialog at a time; a failure is shown in it.
  run(step) {
    this.queue = (this.queue || Promise.resolve()).then(step).catch(err => { this.message.textContent = `검사하지 못했습니다: ${err.message}`; });
    return this.queue;
  }

  // Goes on to the next marked word.
  async next() {
    const walk = this.walk;
    if (!walk) return;
    this.show(null, '검사하는 중…');
    const order = this.order();
    let k = order.findIndex(o => o.list === walk.list && o.para === walk.para);
    if (k < 0) { k = 0; walk.off = 0; }
    const startK = Math.max(0, order.findIndex(o => o.list === walk.start.list && o.para === walk.start.para));
    for (let guard = 0; guard <= 2 * order.length; guard++) {
      if (k >= order.length) {
        if (walk.wrapped) break;
        walk.wrapped = true;
        k = 0;
        walk.off = 0;
      }
      if (walk.wrapped && k > startK) break;
      const where = order[k];
      const p = this.paraOf(where);
      if (p) {
        if (!this.cache.has(flat(p))) {
          await this.ensure(order.slice(k, k + BATCH_TEXTS).map(o => this.paraOf(o)).filter(Boolean));
          if (this.walk !== walk) return; // closed or started again meanwhile
        }
        const limit = walk.wrapped && k === startK ? walk.start.off : Infinity;
        const hit = this.issues(p).find(i => i.a >= walk.off && i.a < limit);
        if (hit) {
          Object.assign(walk, { list: where.list, para: where.para, off: hit.a });
          await this.present({ ...hit, list: where.list, para: where.para });
          return;
        }
      }
      k++;
      walk.off = 0;
      if (k < order.length) Object.assign(walk, order[k]);
    }
    this.show(null, '맞춤법 검사를 마쳤습니다.');
  }

  async present(at) {
    const ed = this.editor;
    ed.setSel({ list: at.list, para: at.para, off: at.a }, { list: at.list, para: at.para, off: at.b });
    ed.scrollToCaret();
    const list = await this.suggestions(at);
    if (!this.walk) return;
    this.show(at, at.note || '사전에 없는 말입니다.', list);
  }

  show(at, message, list = []) {
    this.current = at;
    this.message.textContent = message;
    const text = at ? flat(this.paraOf(at)) : '';
    this.context_.textContent = at ? `${at.a > 20 ? '…' : ''}${text.slice(Math.max(0, at.a - 20), at.b + 20).replaceAll(GAP, ' ')}` : '';
    this.wordEl.textContent = at ? at.word : '';
    this.list.textContent = '';
    for (const s of list) this.list.append(h('option', { value: s, text: s }));
    if (list.length) this.list.selectedIndex = 0;
    this.input.value = list[0] ?? (at ? at.word : '');
    for (const b of [this.btnReplace, this.btnAll]) b.disabled = !at || this.locked;
    for (const b of [this.btnSkip, this.btnSkipAll]) b.disabled = !at;
    this.btnAdd.disabled = !at || !WORD.test(at.word);
    this.input.disabled = !at || this.locked;
    this.lock.hidden = !this.locked;
    (at ? (this.locked ? this.btnSkip : this.input) : this.btnClose).focus(); // (Esc keeps working)
  }

  // The word shown is still where it was.
  still(at) {
    const p = at && this.paraOf(at);
    return !!p && flat(p).slice(at.a, at.b) === at.word;
  }

  act(what) {
    return this.run(async () => {
      const at = this.current;
      const walk = this.walk;
      if (!at || !walk) return;
      if (!this.still(at)) { await this.next(); return; }
      const text = this.input.value;
      if (what === 'skip') {
        walk.off = at.a + 1;
      } else if (what === 'skipAll') {
        this.ignore(at.word);
      } else if (what === 'add') {
        this.addWord(at.word);
      } else if (what === 'replace') {
        if (this.locked) return;
        if (walk.start.list === at.list && walk.start.para === at.para && at.a < walk.start.off) walk.start.off += text.length - at.word.length;
        this.replace([at], text);
        walk.off = at.a + text.length;
      } else if (what === 'all') {
        if (this.locked) return;
        this.show(null, '모두 바꾸는 중…');
        await this.ensure(this.order().map(o => this.paraOf(o)).filter(Boolean));
        const places = this.order().flatMap(o => this.issues(this.paraOf(o)).filter(i => i.word === at.word).map(i => ({ ...i, ...o })));
        if (this.replace(places, text)) this.toast(`${places.length}곳을 바꾸었습니다.`);
        walk.off = at.a + text.length;
      }
      await this.next();
    });
  }

  build() {
    const btn = (id, text, run) => {
      const b = h('button', { id, type: 'button', text });
      b.addEventListener('click', run);
      return b;
    };
    this.message = h('div', { id: 'spell-message', class: 'spell-message', role: 'status' });
    this.wordEl = h('b', { id: 'spell-word' });
    this.context_ = h('div', { id: 'spell-context', class: 'spell-context' });
    this.input = h('input', { id: 'spell-input', 'aria-label': '바꿀 말', spellcheck: 'false', autocomplete: 'off' });
    this.list = h('select', { id: 'spell-list', size: '5', 'aria-label': '제안하는 말' });
    this.list.addEventListener('change', () => { this.input.value = this.list.value; });
    this.list.addEventListener('dblclick', () => this.act('replace'));
    this.lock = h('div', { class: 'spell-lock', hidden: true, text: '읽기 전용 문서라서 바꿀 수 없습니다.' });
    this.btnReplace = btn('spell-replace', '바꾸기', () => this.act('replace'));
    this.btnAll = btn('spell-all', '모두 바꾸기', () => this.act('all'));
    this.btnSkip = btn('spell-skip', '지나가기', () => this.act('skip'));
    this.btnSkipAll = btn('spell-skipall', '모두 지나가기', () => this.act('skipAll'));
    this.btnAdd = btn('spell-add', '사용자 사전에 추가', () => this.act('add'));
    const close = this.btnClose = btn('spell-close', '✕', () => this.close());
    close.setAttribute('aria-label', '닫기');
    this.panel = h('div', { id: 'spellbar', role: 'dialog', 'aria-label': '맞춤법 검사', hidden: true },
      h('div', { class: 'head' }, h('span', { text: '맞춤법 검사' }), close),
      this.message,
      h('div', { class: 'found' }, this.wordEl, this.context_),
      h('label', { class: 'f' }, h('span', { text: '바꿀 말' }), this.input),
      this.list, this.lock,
      h('div', { class: 'row' }, this.btnReplace, this.btnAll),
      h('div', { class: 'row' }, this.btnSkip, this.btnSkipAll, this.btnAdd));
    this.panel.addEventListener('keydown', e => {
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === 'Escape') { e.preventDefault(); this.close(); }
      else if (e.key === 'Enter' && e.target.tagName !== 'BUTTON') { e.preventDefault(); if (!this.btnReplace.disabled) this.act('replace'); }
    });
    document.body.append(this.panel);
  }

  // -- 맞춤법 사용자 사전 --------------------------------------------------------------------------

  openWords() {
    const box = h('textarea', { id: 'spell-words', rows: '12', cols: '30', spellcheck: 'false', 'aria-label': '사용자 사전의 낱말 (한 줄에 하나)' });
    box.value = this.cfg.words.join('\n');
    const count = h('div', { class: 'info', text: `${this.cfg.words.length}개. 한 줄에 한 낱말씩, 한글로만 씁니다. 지우려면 그 줄을 지웁니다. 이 브라우저에만 저장됩니다.` });
    const file = h('input', { id: 'spell-words-file', type: 'file', accept: '.txt,text/plain', hidden: true });
    file.addEventListener('change', async () => {
      const f = file.files[0];
      file.value = '';
      if (!f) return;
      if (f.size > 1 << 20) { count.textContent = '1MB보다 큰 파일은 가져올 수 없습니다.'; return; }
      const { words, bad } = parseWords(`${box.value}\n${await f.text()}`);
      box.value = words.join('\n');
      count.textContent = `${words.length}개${bad ? ` (한글 낱말이 아닌 ${bad}개는 뺐습니다)` : ''}. 설정을 누르면 저장합니다.`;
    });
    const load = h('button', { type: 'button', id: 'spell-words-import', text: '가져오기…' });
    load.addEventListener('click', () => file.click());
    const save = h('button', { type: 'button', id: 'spell-words-export', text: '내보내기' });
    save.addEventListener('click', () => {
      const a = h('a', { href: URL.createObjectURL(new Blob([`${parseWords(box.value).words.join('\n')}\n`], { type: 'text/plain' })), download: '맞춤법-사용자사전.txt' });
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    });
    return openDialog(this.editor, {
      id: 'spell-words-dialog', title: '맞춤법 사용자 사전', okLabel: '설정', rows: [],
      extra: h('div', {}, box, count, h('div', { class: 'spell-words-tools' }, load, save, file)),
      onApply: () => {
        const { words, bad } = parseWords(box.value);
        if (bad) return `한글 낱말이 아닌 것이 ${bad}개 있습니다.`;
        return this.setWords(words) ? null : '이 브라우저에 저장할 수 없습니다.';
      },
    });
  }
}

export function setupSpell({ editor, call, toast }) {
  const spell = new Spell(editor, { call, toast });
  spell.install();
  return spell;
}
