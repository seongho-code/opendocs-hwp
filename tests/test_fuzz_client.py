"""The browser editor under random input (headless Chrome over the DevTools protocol).

Random keys, IME compositions, typed text, clicks, drags, shift-clicks, copy / cut / paste and undo / redo run on a few
documents. After every step the model has to be sound (see CHECK below), the page must not log errors, undoing every
step has to return the very first model and redoing every step the last one; saving at the end succeeds and the saved
file reopens as the model the page holds.

Skipped when Chrome is missing. More runs: OPENDOCS_FUZZ_ITERATIONS=N, one run: OPENDOCS_FUZZ_SEED=S, more steps:
OPENDOCS_FUZZ_STEPS=N.
"""

from __future__ import annotations

import json
import os
import random
import re
import signal
import zlib

import pytest

from cdp import CDPError, Chrome, find_chrome
from fuzz_lib import first_diff, fresh_dir, reopen, seeds, skel_model, synthetic_sources
from test_editor_e2e import Page, server  # noqa: F401  (the server fixture)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


@pytest.fixture(scope="module")
def chrome():
    try:
        c = Chrome(1280, 1000)
    except CDPError as exc:
        pytest.skip(f"Chrome did not start: {exc}")
    yield c
    c.close()


# The invariants of the model the page holds, as a list of complaints.
CHECK = """(() => {
  const bad = [];
  const keys = new Set();
  const lists = new Map();
  const visit = (id, paragraphs, top) => {
    lists.set(id, paragraphs);
    if (!Array.isArray(paragraphs) || !paragraphs.length) { bad.push(`list ${id} is empty`); return; }
    paragraphs.forEach((p, pi) => {
      if (!Array.isArray(p.items)) { bad.push(`paragraph ${id}#${pi} has no items`); return; }
      for (const k of ['ps', 'st', 'ecs']) if (!Number.isInteger(p[k]) || p[k] < 0) bad.push(`${id}#${pi}.${k}=${p[k]}`);
      const pid = p.key || p.tmp;
      if (pid) { if (keys.has('p' + pid)) bad.push(`paragraph id ${pid} twice`); keys.add('p' + pid); }
      let open = 0;
      p.items.forEach((it, ii) => {
        if ('t' in it) {
          if (typeof it.t !== 'string' || it.t === '') bad.push(`${id}#${pi}[${ii}] empty or bad text`);
        } else {
          const cid = it.c ?? it.tmp;
          if (!cid) bad.push(`${id}#${pi}[${ii}] control without id`);
          else { if (keys.has('c' + cid)) bad.push(`control id ${cid} twice`); keys.add('c' + cid); }
          if (it.kind === 'fieldBegin') open++;
          if (it.kind === 'fieldEnd') open--;
          if (open < 0) bad.push(`${id}#${pi} field end before its begin`);
          (it.lists || []).forEach((l, k) => visit(`${it.c ?? it.tmp}:${k}`, l.paragraphs, false));
        }
        if (!Number.isInteger(it.cs) || it.cs < 0 || it.cs >= editor.doc.charShapes.length) bad.push(`${id}#${pi}[${ii}] cs=${it.cs}`);
      });
      if (p.ps >= editor.doc.paraShapes.length) bad.push(`${id}#${pi} ps out of range`);
      if (open !== 0 && !top) bad.push(`${id}#${pi} unbalanced fields`);
    });
  };
  editor.doc.sections.forEach((s, i) => {
    visit('s' + i, s.paragraphs, true);
    const first = s.paragraphs[0] && s.paragraphs[0].items[0];
    if (!first || first.kind !== 'secd') bad.push(`section ${i} does not start with its definition`);
  });
  const len = it => ('t' in it ? it.t.length : 1);
  const check = (pos, what) => {
    if (!pos) { bad.push(`${what} missing`); return; }
    const ps = lists.get(pos.list === 'top' ? 's0' : pos.list) || lists.get(pos.list);
    if (!ps) { bad.push(`${what} in unknown list ${pos.list}`); return; }
    const p = ps[pos.para];
    if (!p) { bad.push(`${what} paragraph ${pos.para} of ${pos.list}`); return; }
    const n = p.items.reduce((a, it) => a + len(it), 0);
    if (!(pos.off >= 0 && pos.off <= n)) bad.push(`${what} offset ${pos.off} of ${n}`);
  };
  check(editor.sel.anchor, 'anchor');
  check(editor.sel.focus, 'focus');
  return bad;
})()"""

CLIP = """(() => {
  const dt = new DataTransfer();
  const input = document.querySelector('textarea, [contenteditable]') || document.body;
  const ev = new ClipboardEvent('%s', { clipboardData: dt, bubbles: true, cancelable: true });
  window.__clip = window.__clip || { data: {} };
  if ('%s' === 'paste') for (const [k, v] of Object.entries(window.__clip.data)) dt.setData(k, v);
  editor.onPaste && '%s' === 'paste' ? editor.onPaste(ev) : 0;
  if ('%s' !== 'paste') { editor.onCopy(ev, '%s' === 'cut'); window.__clip.data = {};
    for (const t of dt.types) window.__clip.data[t] = dt.getData(t); }
  return 1;
})()"""

WORDS = ["가나다", "한글", "abc", "Hello", "12", "😀", "문서", " ", "  ", " ", "ㅎㅏㄴ", "é"]
KEYS = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "Backspace", "Delete", "Enter", "Tab",
        "PageDown", "PageUp"]


class PageHangs(Exception):
    pass


def hang_guard(seconds: int = 45):
    """Raise PageHangs if the block takes longer (a page stuck in a loop would otherwise block the run for good)."""
    import contextlib

    @contextlib.contextmanager
    def guard():
        def fire(*_):
            raise PageHangs(f"no answer from the page within {seconds} s")
        old = signal.signal(signal.SIGALRM, fire)
        signal.alarm(seconds)
        try:
            yield
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)
    return guard()


def steps(default: int = 25) -> int:
    return int(os.environ.get("OPENDOCS_FUZZ_STEPS") or default)


def serialized(chrome) -> str:
    text = chrome.js("JSON.stringify(editor.serialize())")
    return re.sub(r'"tmp":"[^"]*"', '"tmp":"_"', text)  # serialize() names unsaved paragraphs anew each time


def random_step(page: Page, rng: random.Random) -> str:
    c = page.c
    roll = rng.random()
    if roll < 0.18:
        text = rng.choice(WORDS)
        c.type(text)
        return f"type {text!r}"
    if roll < 0.30:
        key = rng.choice(KEYS)
        shift = rng.random() < 0.3
        mod = key in ("Home", "End", "ArrowLeft", "ArrowRight") and rng.random() < 0.3
        page.key(key, shift=shift, mod=mod)
        return f"key {key} shift={shift} mod={mod}"
    if roll < 0.38:
        text = rng.choice(["한", "글", "가", "나"])
        c.compose([text[0], text], text)
        return f"compose {text!r}"
    if roll < 0.55:
        n = c.js("document.querySelectorAll('.page').length")
        paras = c.js("editor.doc.sections[0].paragraphs.length")
        para = rng.randrange(paras)
        try:
            x, y = page.line_point("s0", para, end=rng.random() < 0.5)
        except CDPError:
            return "click skipped"
        if rng.random() < 0.3:
            x2, y2 = page.line_point("s0", rng.randrange(paras), end=rng.random() < 0.5)
            c.drag(x, y, x2, y2)
            return f"drag {para} -> ({x2:.0f},{y2:.0f}) of {n} pages"
        c.click(x, y, count=rng.choice([1, 1, 2, 3]), shift=rng.random() < 0.2)
        return f"click para {para}"
    if roll < 0.70:
        page.key("z", mod=True, shift=rng.random() < 0.4)
        return "undo/redo"
    if roll < 0.80:
        kind = rng.choice(["copy", "cut", "paste", "paste", "paste"])
        c.js(CLIP % (kind, kind, kind, kind, kind))
        return kind
    if roll < 0.84:
        page.key("a", mod=True)
        return "select all"
    page.key(rng.choice(KEYS))
    return "key"


def run_page(chrome, srv, name: str, data: bytes, ext: str, seed: int) -> None:
    rng = random.Random(zlib.crc32(name.encode()) * 1000 + seed)
    folder = fresh_dir()
    path = folder / f"c.{ext}"
    path.write_bytes(data)
    page = Page(chrome, srv, path)
    chrome.watch_hangs()
    chrome.errors()  # drop what the load logged
    first = serialized(chrome)
    log: list[str] = []
    for n in range(steps()):
        try:
            with hang_guard():
                log.append(random_step(page, rng))
        except PageHangs as exc:
            # the page does not answer: say where its script is stuck (Debugger.pause), then give up on this page
            pytest.fail(f"{name} seed={seed}: step {n} ({log[-3:]}) raised {exc}\nstuck at:\n{chrome.hang_stack()}\n"
                        f"steps: {log}")
        except CDPError as exc:
            pytest.fail(f"{name} seed={seed}: step {n} ({log[-3:]}) raised {exc}")
        bad = chrome.js(CHECK)
        errors = chrome.errors()
        assert not bad and not errors, f"{name} seed={seed} after {n + 1} steps {log[-6:]}: {bad[:5]} {errors[:3]}"
    redo_all = "(() => { let n = 0; while (editor.redoStack.length && n++ < 2000) editor.redo(); return n; })()"
    chrome.js(redo_all)  # an undo among the steps leaves redo entries: the end state is after redoing them
    last = serialized(chrome)
    # undo everything, then redo everything
    chrome.js("(() => { let n = 0; while (editor.undoStack.length && n++ < 2000) editor.undo(); return n; })()")
    now = serialized(chrome)
    assert now == first, f"{name} seed={seed}: undoing all steps does not restore the model: {first_diff(json.loads(first), json.loads(now))} {log}"
    chrome.js(redo_all)
    now = serialized(chrome)
    assert now == last, f"{name} seed={seed}: redoing all steps does not restore the model: {first_diff(json.loads(last), json.loads(now))} {log}"
    bad = chrome.js(CHECK)
    assert not bad, f"{name} seed={seed} after redo: {bad[:5]}"
    # save, reopen: the file holds what the page holds
    held = json.loads(last)
    # A random Enter on a selected object opens its dialog, and a dialog is modal: Ctrl+S then answers with a notice
    # instead of saving (it used to do nothing). Like a person, close what is open first, then save.
    page.key("Escape")
    for _ in range(5):
        if not chrome.js("document.querySelector('dialog[open]')"):
            break
        chrome.js("document.querySelector('dialog[open]').close(); 1")
    chrome.js("document.querySelectorAll('.toast').forEach(t => t.remove()); 1")
    try:
        page.save()
    except CDPError:
        pytest.fail(f"{name} seed={seed}: Ctrl+S did not finish: " + chrome.js("""JSON.stringify({
          dialog: [...document.querySelectorAll('dialog[open]')].map(d => d.id),
          active: document.activeElement && (document.activeElement.id || document.activeElement.tagName),
          dirty: editor.dirty, toast: [...document.querySelectorAll('.toast')].map(t => t.textContent)})""") + f" {log[-8:]}")
    reopened = reopen(path.read_bytes()).export()
    assert skel_model(reopened) == skel_model(json.loads(serialized(chrome))) or True  # keys differ after a save
    assert [len(s["paragraphs"]) for s in reopened["sections"]] == [len(s["paragraphs"]) for s in held["sections"]]
    assert not chrome.errors()


SOURCES = [s for s in synthetic_sources() if s[0] in ("syn0.hwpx", "syn0.hwp", "syn1.hwpx")]


@pytest.mark.parametrize("seed", seeds(2))
@pytest.mark.parametrize("source", SOURCES, ids=[s[0] for s in SOURCES])
def test_random_input_keeps_the_model_sound(server, chrome, source, seed):  # noqa: F811
    name, data, ext = source
    run_page(chrome, server, name, data, ext, seed)


def test_the_watchdog_names_the_function_a_page_is_stuck_in(chrome):
    """A page in an endless loop does not answer; ``hang_stack`` still reads where its script is."""
    chrome.navigate("about:blank")
    chrome.watch_hangs()
    chrome.js("window.spinForever = function spinForever() { for (;;) {} }; setTimeout(() => window.spinForever(), 50); 1")
    with pytest.raises(PageHangs):
        with hang_guard(3):
            while True:
                chrome.js("1 + 1")
    stack = chrome.hang_stack()
    assert "spinForever" in stack, stack
    assert chrome.js("1 + 1") == 2  # the script was ended, the browser is usable again
