"""Benchmark harness for the browser editor on large documents (used by
tests/test_editor_perf.py and runnable directly):

    PYTHONPATH=src:tests python tests/perf_bench.py 300 hwpx [workdir]

Times (milliseconds): server open/export, page ready, keystroke-to-paint when
typing at several places, Enter/Backspace, pasting 50 paragraphs, scrolling,
find-all, save without and with an edit.
"""

from __future__ import annotations

import json
import shutil
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

from cdp import Chrome
from opendocs_hwp.app.server import EditorServer
from perf_docs import build

# a frame later: layout + paint have happened (requestAnimationFrame fires before paint, setTimeout after)
FRAME = "await new Promise(r => requestAnimationFrame(() => setTimeout(r, 0)));"


def stats(xs: list[float]) -> dict:
    xs = sorted(xs)
    return {"n": len(xs), "median": round(xs[len(xs) // 2], 1), "max": round(xs[-1], 1)}


class Bench:
    def __init__(self, path: Path, chrome: Chrome | None = None) -> None:
        self.path = path
        self.server = EditorServer(0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.own_chrome = chrome is None
        self.chrome = chrome or Chrome(1280, 900)
        self.out: dict = {}

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        if self.own_chrome:
            self.chrome.close()

    def js(self, body: str):
        return self.chrome.js(f"(async () => {{ {body} }})()")

    # -- scenarios --

    def open(self) -> None:
        c = self.chrome
        t = time.perf_counter()
        doc = self.server.session.open(str(self.path))
        self.out["server_open"] = round((time.perf_counter() - t) * 1000)
        t = time.perf_counter()
        body = json.dumps(self.server.session.payload(doc), ensure_ascii=False).encode()
        self.out["server_export"] = round((time.perf_counter() - t) * 1000)
        self.out["payload_kb"] = len(body) // 1024
        c.js("window.editor && editor.markSaved(editor.doc, {}); 1")
        c.navigate("about:blank")
        t = time.perf_counter()
        c.navigate(self.server.url + f"#doc={doc.id}")
        c.wait(f"window.editor && window.editor.layout && document.body.classList.contains('ready') && editor.docId === '{doc.id}'",
               timeout=180)
        self.out["page_ready"] = round((time.perf_counter() - t) * 1000)
        self.js(FRAME)
        self.out["open_total"] = self.out["server_open"] + self.out["server_export"] + self.out["page_ready"]
        self.out["pages"] = c.js("editor.layout.pages.length")

    def goto_page(self, k: int) -> dict:
        """Put the caret in the middle of a line of page k (0-based) and show it."""
        return self.js(f"""
          const page = editor.layout.pages[{k}];
          const e = page.items.filter(x => x.k === 'line' && x.zone === 'body')[3] || page.items.find(x => x.k === 'line');
          const line = e.L.lines[e.li];
          const pos = {{list: e.list, para: e.pi, off: Math.floor((line.start + line.end) / 2)}};
          editor.setSel(pos, pos);
          {FRAME}
          return pos;""")

    def typing(self, k: int, count: int = 12) -> dict:
        self.goto_page(k)
        times = self.js(f"""
          const ts = [], ss = [];
          for (let i = 0; i < {count}; i++) {{
            const t0 = performance.now();
            editor.insertInline('가');
            ss.push(performance.now() - t0);
            {FRAME}
            ts.push(performance.now() - t0);
          }}
          return [ts, ss];""")
        return {"paint": stats(times[0]), "sync": stats(times[1])}

    def enter_backspace(self, k: int) -> dict:
        self.goto_page(k)
        r = self.js(f"""
          const a = [], b = [];
          for (let i = 0; i < 4; i++) {{
            let t0 = performance.now();
            editor.splitParagraph();
            {FRAME}
            a.push(performance.now() - t0);
            t0 = performance.now();
            editor.backspace();
            {FRAME}
            b.push(performance.now() - t0);
          }}
          return [a, b];""")
        return {"enter": stats(r[0]), "backspace": stats(r[1])}

    def paste(self, k: int) -> dict:
        self.goto_page(k)
        t = self.js(f"""
          const text = Array.from({{length: 50}}, (_, i) => '붙여넣은 문단 ' + i + ' 가나다라마바사 hello world 한글 편집기').join('\\n');
          const t0 = performance.now();
          editor.insertText(text);
          {FRAME}
          return performance.now() - t0;""")
        return {"paste50": round(t, 1)}

    def scroll(self) -> dict:
        r = self.js(f"""
          const sc = editor.scroller;
          sc.scrollTop = 0; {FRAME}
          const step = sc.clientHeight * 0.9, ts = [];
          const t00 = performance.now();
          const n = Math.min(Math.ceil((sc.scrollHeight - sc.clientHeight) / step), 150);
          const stride = Math.max(Math.ceil((sc.scrollHeight - sc.clientHeight) / step / n), 1) * step;
          for (let y = 0; y < sc.scrollHeight; y += stride) {{
            const t0 = performance.now();
            sc.scrollTop = y;
            {FRAME}
            ts.push(performance.now() - t0);
          }}
          return [ts, performance.now() - t00];""")
        return {"scroll_step": stats(r[0]), "scroll_total": round(r[1])}

    def find_all(self) -> dict:
        r = self.js(f"""
          const t0 = performance.now();
          finder.open(); finder.q.value = '한글'; finder.search();
          const sync = performance.now() - t0;
          {FRAME}
          const total = performance.now() - t0;
          const count = finder.count.textContent;
          finder.close();
          return [sync, total, count];""")
        return {"find_sync": round(r[0], 1), "find_paint": round(r[1], 1), "find_count": r[2]}

    def save(self, edit: bool) -> float:
        return self.js(f"""
          if ({str(edit).lower()}) {{ editor.insertInline('저'); }}
          const token = sessionStorage.getItem('opendocs-token');
          const t0 = performance.now();
          const model = editor.serialize();
          const t1 = performance.now();
          const res = await fetch('/api/doc/' + editor.docId + '/save', {{method: 'POST',
            headers: {{'X-OpenDocs-Token': token, 'Content-Type': 'application/json'}}, body: JSON.stringify({{model, path: null}})}});
          const data = await res.json();
          if (!res.ok) throw new Error(data.error);
          editor.markSaved(editor.doc, data.created);
          return [t1 - t0, performance.now() - t0];""")

    def run(self, scenarios: tuple[str, ...] = ("open", "typing", "enter", "paste", "scroll", "find", "save")) -> dict:
        self.open()
        n = self.out["pages"]
        spots = sorted({0, min(150, n // 2), min(500, n - 1)})
        if "typing" in scenarios:
            for k in spots:
                self.out[f"typing_p{k + 1}"] = self.typing(k)
        if "enter" in scenarios:
            for k in spots:
                self.out[f"enter_p{k + 1}"] = self.enter_backspace(k)
        if "paste" in scenarios:
            self.out["paste"] = self.paste(spots[len(spots) // 2])
        if "scroll" in scenarios:
            self.out["scroll"] = self.scroll()
        if "find" in scenarios:
            self.out["find"] = self.find_all()
        if "save" in scenarios:
            a = self.save(False)
            b = self.save(True)
            self.out["save"] = {"unchanged_serialize": round(a[0]), "unchanged_total": round(a[1]),
                                "edit_serialize": round(b[0]), "edit_total": round(b[1])}
        self.out["errors"] = self.chrome.errors()[:3]
        return self.out


def make_doc(workdir: Path, pages: int, fmt: str) -> Path:
    path = workdir / f"doc{pages}.{fmt}"
    if not path.exists():
        path.write_bytes(build(pages, fmt=fmt))
    return path


def main() -> None:
    pages = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    fmt = sys.argv[2] if len(sys.argv) > 2 else "hwpx"
    work = Path(sys.argv[3]) if len(sys.argv) > 3 else Path(tempfile.mkdtemp(prefix="opendocs-perf-"))
    work.mkdir(parents=True, exist_ok=True)
    src = make_doc(work, pages, fmt)
    run_dir = Path(tempfile.mkdtemp(prefix="opendocs-perf-run-"))
    path = run_dir / src.name
    shutil.copy(src, path)
    bench = Bench(path)
    try:
        print(json.dumps(bench.run(), ensure_ascii=False, indent=1))
    finally:
        bench.close()
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    # a run outside pytest must not leave autosave copies or recent files in the user's cache
    os.environ.setdefault("OPENDOCS_HWP_CACHE", tempfile.mkdtemp(prefix="opendocs-cache-"))
    main()
