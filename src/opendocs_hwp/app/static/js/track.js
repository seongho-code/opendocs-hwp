// Tracked changes (변경 추적) in the editor: the view switch (최종본 및 변경 내용 / 최종본 / 원본), 변경 내용 적용 /
// 취소 for the change at the caret, a selection or the whole document, 변경 내용 기록 (Ctrl+Shift+E) and the
// tooltip with author and date. The document model and its rules are in trackmodel.js and app/track.py;
// drawing the marks is done by layout.js (virtual character shapes, hidden atoms).

import * as M from './model.js';
import * as T from './trackmodel.js';

const AUTHOR_KEY = 'opendocs-track-author';
const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

const isoNow = () => new Date().toISOString().replace(/\.\d+Z$/, 'Z');

export const VIEW_LABELS = { all: '최종본 및 변경 내용', final: '최종본', original: '원본' };
const KIND_LABEL = { Insert: '삽입', Delete: '삭제', CharShape: '글자 모양', ParaShape: '문단 모양' };

// What recording cannot put into marks (the kinds of trackmodel.js record()).
const UNRECORDED = {
  char: '글자 모양 변경은',
  para: '문단 모양·스타일 변경은',
  table: '표의 줄·칸·속성 변경은',
  object: '개체의 크기·위치·속성 변경은',
  move: '개체를 옮긴 것은',
  page: '쪽·구역·단 설정 변경은',
  furniture: '머리말·꼬리말·쪽 번호 따위를 넣고 지운 것은',
  other: '이 편집의 일부는',
};

export function formatDate(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

// A line for the tooltip of a change: "홍길동 · 삽입 · 2023-02-07 10:21".
export function describe(doc, tc) {
  const c = T.changeOf(doc, tc);
  if (!c) return '';
  return `${c.authorName} · ${KIND_LABEL[c.type] || c.type} · ${formatDate(c.date)}`;
}

const methods = {
  // ---- state ----

  get trackAuthor() {
    if (this._trackAuthor === undefined) {
      try { this._trackAuthor = localStorage.getItem(AUTHOR_KEY) || ''; } catch (err) { this._trackAuthor = ''; }
    }
    return this._trackAuthor;
  },

  set trackAuthor(name) {
    this._trackAuthor = (name || '').trim();
    try { localStorage.setItem(AUTHOR_KEY, this._trackAuthor); } catch (err) { /* storage may be unavailable */ }
  },

  setTrackView(view) {
    if (!T.VIEWS.includes(view) || view === this.trackView) return;
    this.trackView = view;
    this.update({ scroll: false });
  },

  // 변경 내용 기록. Without a stored author name it asks for one first.
  setRecording(on) {
    if (on && !this.trackAuthor) {
      this.askTrackAuthor(name => { if (name) { this.recording = true; this.onChange(this); } });
      return;
    }
    this.recording = !!on;
    this.onChange(this);
  },

  toggleRecording() { this.setRecording(!this.recording); },

  // ---- recording (called by Editor.commit) ----

  recordEdit(doc, sel) {
    const name = this.trackAuthor;
    if (!name) return { doc, sel };
    const r = T.record(this.doc, doc, sel, { author: name, now: this.trackNow ? this.trackNow() : isoNow(), dir: this.trackDir, oldSel: this.sel });
    this.noteUnrecorded(r.notes);
    return r;
  },

  // Say what the file format's marks could not hold, once for each kind in a document.
  noteUnrecorded(notes) {
    this.trackNoted = this.trackNoted || new Set();
    const fresh = Object.keys(UNRECORDED).filter(k => notes.has(k) && !this.trackNoted.has(k));
    if (!fresh.length) return;
    for (const k of fresh) this.trackNoted.add(k);
    const what = fresh.map(k => UNRECORDED[k]).join(', ');
    this.onTrackNotice?.(`${what} 변경 내용으로 기록되지 않습니다.`);
  },

  // {doc, pos} without the objects of `chunks` that sit inside a tracked deletion (they are about to be pasted).
  takeDeleted({ doc, pos }, chunks) {
    if (!this.recording) return { doc, pos };
    const want = new Set(chunks.flat().filter(it => !('t' in it) && !T.isMark(it)).map(it => it.c));
    let next = doc;
    let at = pos;
    for (const c of want) {
      const where = M.indexOf(next).ctrls.get(c);
      if (!where) continue;
      const p = M.paragraphsOf(next, where.list)[where.para];
      if (!T.hasMarks(p) || !T.itemStates(p)[where.item].del.length) continue;
      if (where.list === at.list && where.para === at.para && M.offsetOfItem(p, where.item) < at.off) at = { ...at, off: at.off - 1 };
      next = M.withPara(next, where.list, where.para, { ...p, items: M.mergeItems(p.items.filter((it, i) => i !== where.item)) });
    }
    return { doc: next, pos: at };
  },

  // ---- saving ----

  // The model for the server: changes the editor made that no mark refers to (typed, then deleted again) are not
  // sent; the ones the file has are (the server drops those no mark refers to either).
  withTrack(model) {
    if (!model.track) return model;
    const used = T.allChanges(model);
    const known = this.trackKnown || new Set();
    return { ...model, track: { ...model.track, changes: model.track.changes.filter(c => known.has(c.id) || used.has(c.id)) } };
  },

  trackSaved(doc) {
    this.trackKnown = this.trackKnown || new Set();
    for (const id of T.allChanges(doc)) this.trackKnown.add(id);
  },

  // ---- accept / reject ----

  // The change ids a command works on: scope "caret" (the selection, or the change at the caret), or "all".
  changesFor(scope) {
    if (scope === 'all') return T.allChanges(this.doc);
    return T.changesInSel(this.doc, this.sel);
  },

  // 변경 내용 적용 ('accept') / 취소 ('reject'). Returns the number of changes resolved.
  resolveChanges(mode, scope = 'caret') {
    const tcs = this.changesFor(scope);
    if (!tcs.size) return 0;
    const r = T.resolve(this.doc, tc => tcs.has(tc), mode);
    if (r.doc === this.doc) return 0;
    const clamp = pos => {
      const paras = M.paragraphsOf(r.doc, pos.list);
      const para = Math.min(pos.para, paras.length - 1);
      return { list: pos.list, para, off: Math.min(pos.off, M.paraLen(paras[para])) };
    };
    const [s] = M.orderedSel(this.sel);
    const pos = clamp(s);
    this.commit(r.doc, { anchor: pos, focus: pos }, { noTrack: true });
    return tcs.size;
  },

  acceptChanges(scope) { return this.resolveChanges('accept', scope); },
  rejectChanges(scope) { return this.resolveChanges('reject', scope); },

  hasTrackedChanges() { return T.hasChanges(this.doc); },

  // The entries the right-click menu shows when the caret or selection touches a change.
  trackContext() {
    if (!this.doc || !T.hasChanges(this.doc)) return [];
    const near = T.changesInSel(this.doc, this.sel);
    if (!near.size) return [];
    return [
      { id: 'track-accept', label: '변경 내용 적용', run: () => this.acceptChanges('caret') },
      { id: 'track-reject', label: '변경 내용 취소', run: () => this.rejectChanges('caret') },
    ];
  },

  // Ctrl+Shift+E (⌘⇧E on a Mac): 변경 내용 기록 on/off.
  trackKey(e) {
    const mod = isMac ? e.metaKey : e.ctrlKey;
    if (mod && e.shiftKey && !e.altKey && e.code === 'KeyE') {
      e.preventDefault();
      this.toggleRecording();
      return true;
    }
    return false;
  },

  // ---- tooltip ----

  // The tooltip text for the text under the mouse, or "".
  trackTipAt(clientX, clientY) {
    if (!this.doc || !this.layout || this.trackView === 'final' || this.trackView === 'original') return '';
    const pos = this.hit(clientX, clientY);
    if (!pos) return '';
    const p = M.paraAt(this.doc, pos);
    if (!p || !T.hasMarks(p)) return '';
    const box = this.caretBox(pos);
    if (!box) return '';
    // the nearest boundary is at the mouse: the character left of it when the mouse is left of the boundary
    const cx = this.pagesEl.getBoundingClientRect().left + box.left;
    const stateAt = off => {
      const hit = M.itemAt(p, off);
      if (!hit || !('t' in hit.it)) return null;
      return T.itemStates(p)[hit.index];
    };
    const prefer = clientX < cx ? [pos.off - 1, pos.off] : [pos.off, pos.off - 1];
    for (const off of prefer) {
      if (off < 0) continue;
      const st = stateAt(off);
      if (!st) continue;
      const tcs = [...st.del, ...st.ins];
      if (tcs.length) return tcs.map(tc => describe(this.doc, tc)).filter(Boolean).join('\n');
    }
    return '';
  },

  // ---- author dialog ----

  askTrackAuthor(done) {
    document.getElementById('track-author-dialog')?.remove();
    const dlg = document.createElement('dialog');
    dlg.id = 'track-author-dialog';
    dlg.className = 'fmt-dialog';
    dlg.innerHTML = '<form method="dialog"><h2>변경 내용 작성자</h2>' +
      '<p>변경 내용을 기록할 때 쓸 이름입니다.</p>' +
      '<label>이름 <input id="track-author-name" maxlength="60" autocomplete="off" spellcheck="false"></label>' +
      '<div class="dlg-error" role="alert"></div>' +
      '<div class="buttons"><button type="button" id="track-author-cancel">취소</button>' +
      '<button type="submit" id="track-author-ok" class="primary">확인</button></div></form>';
    document.body.appendChild(dlg);
    const input = dlg.querySelector('input');
    const err = dlg.querySelector('.dlg-error');
    input.value = this.trackAuthor;
    let result = null;
    dlg.querySelector('#track-author-cancel').addEventListener('click', () => dlg.close());
    dlg.querySelector('form').addEventListener('submit', ev => {
      const name = input.value.trim();
      if (!name || [...name].some(c => c.charCodeAt(0) < 32) || name.length > 60) {
        ev.preventDefault();
        err.textContent = '이름을 1~60자로 쓰세요.';
        return;
      }
      result = name;
    });
    dlg.addEventListener('close', () => {
      dlg.remove();
      if (result) this.trackAuthor = result;
      done?.(result);
      this.focus();
    });
    dlg.showModal();
    input.focus();
  },
};

export function installTrack(Editor) {
  const descriptors = Object.getOwnPropertyDescriptors(methods);
  Object.defineProperties(Editor.prototype, descriptors);
}

// ------------------------------------------------------------------- UI --

// Wires the 검토 toolbar (index.html) and the tooltip. `$` is querySelector.
export function setupTrackUi({ editor, toast, $ }) {
  editor.onTrackNotice = message => toast(message, 'error');
  const record = $('#tr-record');
  const view = $('#tr-view');
  if (!record || !view) return;
  const accept = $('#tr-accept');
  const reject = $('#tr-reject');
  const acceptAll = $('#tr-accept-all');
  const rejectAll = $('#tr-reject-all');
  const author = $('#tr-author');

  const refresh = () => {
    if (!editor.doc) return;
    const any = editor.hasTrackedChanges();
    const near = any && T.changesInSel(editor.doc, editor.sel).size > 0;
    record.setAttribute('aria-pressed', String(!!editor.recording));
    view.value = editor.trackView || 'all';
    accept.disabled = !near;
    reject.disabled = !near;
    acceptAll.disabled = !any;
    rejectAll.disabled = !any;
    author.textContent = editor.trackAuthor ? `작성자: ${editor.trackAuthor}` : '작성자…';
  };
  const previous = editor.onChange;
  editor.onChange = ed => { previous(ed); refresh(); };

  record.addEventListener('click', () => { editor.toggleRecording(); editor.focus(); });
  view.addEventListener('change', () => { editor.setTrackView(view.value); editor.focus(); });
  const run = (fn, mode, scope) => () => {
    const n = fn.call(editor, scope);
    if (!n) toast('적용할 변경 내용이 없습니다.', 'error');
    else toast(`변경 내용 ${n}개를 ${mode === 'accept' ? '적용' : '취소'}했습니다.`);
    editor.focus();
  };
  accept.addEventListener('click', run(editor.acceptChanges, 'accept', 'caret'));
  reject.addEventListener('click', run(editor.rejectChanges, 'reject', 'caret'));
  acceptAll.addEventListener('click', run(editor.acceptChanges, 'accept', 'all'));
  rejectAll.addEventListener('click', run(editor.rejectChanges, 'reject', 'all'));
  author.addEventListener('click', () => editor.askTrackAuthor(() => refresh()));

  const tip = document.createElement('div');
  tip.id = 'track-tip';
  tip.hidden = true;
  tip.setAttribute('role', 'tooltip');
  document.body.appendChild(tip);
  let timer = null;
  const hide = () => { tip.hidden = true; clearTimeout(timer); };
  editor.pagesEl.addEventListener('mousemove', ev => {
    clearTimeout(timer);
    const x = ev.clientX;
    const y = ev.clientY;
    timer = setTimeout(() => {
      const text = editor.trackTipAt(x, y);
      if (!text) { tip.hidden = true; return; }
      tip.textContent = text;
      tip.style.left = `${Math.min(x + 12, window.innerWidth - 260)}px`;
      tip.style.top = `${y + 18}px`;
      tip.hidden = false;
    }, 150);
  });
  editor.pagesEl.addEventListener('mouseleave', hide);
  window.addEventListener('keydown', hide, true);
  refresh();
}
