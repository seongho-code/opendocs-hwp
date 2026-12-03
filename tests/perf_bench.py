"""Benchmark harness for the browser editor on large and heavy documents (used by tests/test_editor_perf.py and
runnable directly):

    PYTHONPATH=src:tests python tests/perf_bench.py 300 hwpx            # the mixed document of 300 pages
    PYTHONPATH=src:tests python tests/perf_bench.py tables300 hwp       # a heavy case (tests/perf_heavy.py CASES)
    PYTHONPATH=src:tests python tests/perf_bench.py all both --out baseline.json [--only typing,save]

Times are milliseconds. Per document: server open/export, page ready (first paint), layout from scratch, keystroke-to-paint
at the start / middle / end and inside a table cell, Enter/Backspace, pasting 500 paragraphs, scrolling, find-all,
select-all + bold, its undo, the autosave snapshot, save without and with an edit (server time, bytes written, parts that
changed) and the JS heap.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from cdp import Chrome
from opendocs_hwp.app.server import EditorServer
from perf_docs import build

# a frame later: layout + paint have happened (requestAnimationFrame fires before paint, setTimeout after)
FRAME = "await new Promise(r => requestAnimationFrame(() => setTimeout(r, 0)));"

ALL = ("open", "layout", "typing", "enter", "paste", "scroll", "find", "bold", "autosave", "save", "memory")


def stats(xs: list[float]) -> dict:
    xs = sorted(xs)
    return {"n": len(xs), "median": round(xs[len(xs) // 2], 1), "p90": round(xs[min(int(len(xs) * 0.9), len(xs) - 1)], 1),
            "max": round(xs[-1], 1)}


def parts(data: bytes) -> dict[str, int]:
    """Name -> a fingerprint of every part of a file (zip member or compound-file stream)."""
    if data[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(__import__("io").BytesIO(data)) as z:
            return {i.filename: hash(z.read(i)) for i in z.infolist()}
    from opendocs_hwp.hwp5.cfb import CompoundFile
    cf = CompoundFile.open(data)
    return {s: hash(cf.read(s)) for s in cf.streams()}


class Bench:
    def __init__(self, path: Path, chrome: Chrome | None = None) -> None:
        self.path = path
        self.server = EditorServer(0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.own_chrome = chrome is None
        self.chrome = chrome or Chrome(1280, 900)
        self.out: dict = {}
        self.save_log: list[dict] = []
        sess = self.server.session
        real = sess.save

        def timed(doc, model, p, **kw):  # server time of every save
            t, c0 = time.perf_counter(), time.process_time()
            try:
                return real(doc, model, p, **kw)
            finally:
                self.save_log.append({"ms": round((time.perf_counter() - t) * 1000),
                                      "cpu": round((time.process_time() - c0) * 1000)})
        sess.save = timed

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        if self.own_chrome:
            self.chrome.close()

    def task_ms(self) -> float:
        """Main-thread task time of the page so far (CDP Performance metrics): CPU, not wall time, so that a machine
        that is busy with other work does not change the numbers."""
        m = {x["name"]: x["value"] for x in self.chrome.call("Performance.getMetrics")["metrics"]}
        return m.get("ThreadTime", m["TaskDuration"]) * 1000

    def js(self, body: str):
        return self.chrome.js(f"(async () => {{ {body} }})()")

    # -- scenarios --

    def open(self) -> None:
        c = self.chrome
        t, c0 = time.perf_counter(), time.process_time()
        doc = self.server.session.open(str(self.path))
        self.out["server_open"] = round((time.perf_counter() - t) * 1000)
        t = time.perf_counter()
        body = json.dumps(self.server.session.payload(doc), ensure_ascii=False).encode()
        self.out["server_export"] = round((time.perf_counter() - t) * 1000)
        self.out["server_cpu"] = round((time.process_time() - c0) * 1000)  # (wall times of a busy machine lie; CPU does not)
        self.out["payload_kb"] = len(body) // 1024
        self.out["file_kb"] = self.path.stat().st_size // 1024
        c.js("window.editor && editor.markSaved(editor.doc, {}); 1")
        c.call("Performance.enable")
        c.navigate("about:blank")
        t = time.perf_counter()
        c.navigate(self.server.url + f"#doc={doc.id}")
        c.wait(f"window.editor && window.editor.layout && document.body.classList.contains('ready') && editor.docId === '{doc.id}'",
               timeout=300)
        self.out["page_ready"] = round((time.perf_counter() - t) * 1000)
        self.js(FRAME)
        self.out["open_total"] = self.out["server_open"] + self.out["server_export"] + self.out["page_ready"]
        self.out["pages"] = c.js("editor.layout.pages.length")
        self.doc = doc

    def layout(self) -> dict:
        r = self.js("""
          const L = await import('/js/layout.js');
          const t0 = performance.now();
          const full = L.layoutDocument(editor.doc, L.makeEnv(editor.doc, { binUrl: editor.binUrl, trackView: 'all' }));
          const t1 = performance.now();
          return [t1 - t0, full.pages.length];""")
        return {"layout_all_pages": round(r[0])}

    def goto_page(self, k: int) -> dict:
        """Put the caret in the middle of a line of page k (0-based) and show it."""
        return self.js(f"""
          const pages = editor.layout.pages;
          let k = {k}, e = null;
          // a page that is all table has no body line: take the nearest page that has one
          for (let d = 0; d < pages.length && !e; d++) for (const j of [k - d, k + d]) {{
            const pg = pages[j];
            if (!pg) continue;
            e = pg.items.filter(x => x.k === 'line' && x.zone === 'body')[3] || pg.items.find(x => x.k === 'line');
            if (e) break;
          }}
          const line = e.L.lines[e.li];
          const pos = {{list: e.list, para: e.pi, off: Math.floor((line.start + line.end) / 2)}};
          editor.setSel(pos, pos);
          {FRAME}
          return pos;""")

    def goto_cell(self) -> bool:
        """Caret in the middle of a table cell (the table with the most cells), if the document has one."""
        return bool(self.js(f"""
          const M = await import('/js/model.js');
          const lists = [...M.indexOf(editor.doc).lists.values()].filter(l => !l.id.startsWith('s') && l.paragraphs.length);
          if (!lists.length) return false;
          const l = lists[Math.floor(lists.length / 2)];
          const p = l.paragraphs[0];
          const pos = {{list: l.id, para: 0, off: M.canonical(p, M.paraLen(p))}};
          editor.setSel(pos, pos);
          {FRAME}
          return true;"""))

    def _type(self, count: int = 12) -> dict:
        t0 = self.task_ms()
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
        return {"paint": stats(times[0]), "sync": stats(times[1]), "cpu": round((self.task_ms() - t0) / count, 1)}

    def typing(self, k: int, count: int = 12) -> dict:
        self.goto_page(k)
        return self._type(count)

    def typing_cell(self) -> dict | None:
        return self._type() if self.goto_cell() else None

    def enter_backspace(self, k: int) -> dict:
        self.goto_page(k)
        t0 = self.task_ms()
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
        return {"enter": stats(r[0]), "backspace": stats(r[1]), "cpu": round((self.task_ms() - t0) / 8, 1)}

    def paste(self, k: int, n: int = 500) -> dict:
        self.goto_page(k)
        t0 = self.task_ms()
        t = self.js(f"""
          const text = Array.from({{length: {n}}}, (_, i) => '붙여넣은 문단 ' + i + ' 가나다라마바사 hello world 한글 편집기').join('\\n');
          const t0 = performance.now();
          editor.insertText(text);
          const sync = performance.now() - t0;
          {FRAME}
          return [sync, performance.now() - t0];""")
        return {f"paste{n}_sync": round(t[0], 1), f"paste{n}": round(t[1], 1), f"paste{n}_cpu": round(self.task_ms() - t0)}

    def scroll(self) -> dict:
        t0 = self.task_ms()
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
        return {"scroll_step": stats(r[0]), "scroll_total": round(r[1]), "scroll_cpu": round(self.task_ms() - t0)}

    def find_all(self) -> dict:
        t0 = self.task_ms()
        r = self.js(f"""
          const t0 = performance.now();
          finder.open(); finder.q.value = '한글'; finder.search();
          const sync = performance.now() - t0;
          {FRAME}
          const total = performance.now() - t0;
          const count = finder.count.textContent;
          finder.close();
          return [sync, total, count];""")
        return {"find_sync": round(r[0], 1), "find_paint": round(r[1], 1), "find_count": r[2], "find_cpu": round(self.task_ms() - t0)}

    def bold_undo(self) -> dict:
        t0 = self.task_ms()
        r = self.js(f"""
          editor.selectAll(); {FRAME}
          let t0 = performance.now();
          editor.toggleChar('bold');
          const s1 = performance.now() - t0;
          {FRAME}
          const p1 = performance.now() - t0;
          t0 = performance.now();
          editor.undo();
          const s2 = performance.now() - t0;
          {FRAME}
          const done = performance.now() - t0;
          const pos = editor.firstPos('s0');
          editor.setSel(pos, pos);  // (typing next must not replace the whole selection)
          return [s1, p1, s2, done];""")
        return {"bold_sync": round(r[0]), "bold_paint": round(r[1]), "undo_sync": round(r[2]), "undo_paint": round(r[3]),
                "bold_undo_cpu": round(self.task_ms() - t0)}

    def autosave(self) -> dict:
        r = self.js("""
          editor.insertInline('저');
          const t0 = performance.now();
          const body = JSON.stringify({ payload: editor.snapshotState() });
          return [performance.now() - t0, body.length];""")
        return {"autosave_stringify": round(r[0]), "autosave_kb": r[1] // 1024}

    def save(self, edit: bool) -> dict:
        before = self.path.read_bytes()
        t0 = self.task_ms()
        n = len(self.save_log)
        r = self.js(f"""
          if ({str(edit).lower()}) {{ editor.insertInline('저'); }}
          const token = sessionStorage.getItem('opendocs-token');
          const t0 = performance.now();
          const model = editor.serialize();
          const t1 = performance.now();
          const body = JSON.stringify({{model, path: null}});
          const t2 = performance.now();
          const res = await fetch('/api/doc/' + editor.docId + '/save', {{method: 'POST',
            headers: {{'X-OpenDocs-Token': token, 'Content-Type': 'application/json'}}, body}});
          const data = await res.json();
          if (!res.ok) throw new Error(data.error);
          editor.markSaved(editor.doc, data.created);
          return [t1 - t0, t2 - t1, performance.now() - t0, body.length];""")
        after = self.path.read_bytes()
        pa, pb = parts(before), parts(after)
        changed = [k for k in pb if pa.get(k) != pb[k]]
        return {"serialize": round(r[0]), "stringify": round(r[1]), "total": round(r[2]), "request_kb": r[3] // 1024, "client_cpu": round(self.task_ms() - t0),
                "server": self.save_log[-1]["ms"] if len(self.save_log) > n else None,
                "server_cpu": self.save_log[-1]["cpu"] if len(self.save_log) > n else None,
                "identical_bytes": before == after, "file_bytes": len(after), "parts_changed": len(changed),
                "parts": len(pb)}

    def memory(self) -> dict:
        c = self.chrome
        try:
            c.call("HeapProfiler.collectGarbage")
            c.call("Performance.enable")
            m = {x["name"]: x["value"] for x in c.call("Performance.getMetrics")["metrics"]}
            return {"js_heap_mb": round(m["JSHeapUsedSize"] / 1048576, 1), "dom_nodes": int(m.get("Nodes", 0))}
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    def run(self, scenarios: tuple[str, ...] = ALL) -> dict:
        def step(name, fn):
            if name in scenarios:
                try:
                    return fn()
                except Exception as exc:  # noqa: BLE001  one failing scenario must not hide the others
                    self.out.setdefault("failed", {})[name] = str(exc)[:300]
            return None

        self.open()
        n = self.out["pages"]
        spots = sorted({0, min(150, n // 2), n // 2, n - 1})
        spots = [spots[0], spots[len(spots) // 2], spots[-1]]
        # what does not change the document first, then the saves of the untouched and the once-edited document
        # (what a user waits for), then the editing scenarios, and a last save of the document after all of them
        if "layout" in scenarios:
            self.out.update(step("layout", self.layout) or {})
        if "scroll" in scenarios:
            self.out["scroll"] = step("scroll", self.scroll)
        if "find" in scenarios:
            self.out["find"] = step("find", self.find_all)
        if "save" in scenarios:
            self.out["save_unchanged"] = step("save", lambda: self.save(False))
            self.out["save_edit"] = step("save", lambda: self.save(True))
        if "typing" in scenarios:
            for k in spots:
                self.out[f"typing_p{k + 1}"] = step("typing", lambda: self.typing(k))
            self.out["typing_cell"] = step("typing", self.typing_cell)
        if "enter" in scenarios:
            for k in (spots[0], spots[1]):
                self.out[f"enter_p{k + 1}"] = step("enter", lambda: self.enter_backspace(k))
        if "paste" in scenarios:
            self.out.update(step("paste", lambda: self.paste(spots[1])) or {})
        if "bold" in scenarios:
            self.out["bold"] = step("bold", self.bold_undo)
        if "autosave" in scenarios:
            self.out["autosave"] = step("autosave", self.autosave)
        if "save" in scenarios:
            self.out["save_many_edits"] = step("save", lambda: self.save(False))
        if "memory" in scenarios:
            self.out["memory"] = step("memory", self.memory)
        self.out["errors"] = self.chrome.errors()[:3]
        return self.out


def _get(d, path):
    for p in path.split("."):
        if not isinstance(d, dict) or p not in d:
            return None
        d = d[p]
    return d


COLUMNS = [("server_cpu", "srvCPU"), ("page_ready", "ready"), ("pages", "pages"),
           ("layout_all_pages", "layout"), ("typing_cell.cpu", "cellCPU"), ("paste500_cpu", "pasteCPU"), ("scroll.scroll_cpu", "scrCPU"),
           ("find.find_cpu", "findCPU"), ("bold.bold_undo_cpu", "boldCPU"),
           ("autosave.autosave_stringify", "auto"), ("save_unchanged.server_cpu", "svUnCPU"), ("save_edit.server_cpu", "svEdCPU"),
           ("memory.js_heap_mb", "heapMB")]


def summary(result: dict) -> str:
    """One line per document: the main numbers (ms); typing = sync median at the first / middle / last page."""
    lines = ["%-16s" % "document" + "".join("%8s" % c[1] for c in COLUMNS) + "  typing CPU first/mid/last  failed"]
    for key, v in result.items():
        typ = [v[x] for x in v if x.startswith("typing_p") and v[x]]
        t = "/".join(str(x.get("cpu")) for x in typ)
        lines.append("%-16s" % key + "".join("%8s" % _get(v, c[0]) for c in COLUMNS) + "  " + t + "  "
                     + str(list((v.get("failed") or {}).keys()) or v.get("error") or ""))
    return "\n".join(lines)


def make_doc(workdir: Path, what, fmt: str) -> Path:
    """`what`: a page count (the mixed document) or the name of a heavy case."""
    path = workdir / f"doc{what}.{fmt}"
    if not path.exists():
        if isinstance(what, int) or str(what).isdigit():
            path.write_bytes(build(int(what), fmt=fmt))
        else:
            from perf_heavy import build_case
            path.write_bytes(build_case(what, fmt))
    return path


def run_one(src: Path, scenarios=ALL, chrome: Chrome | None = None) -> dict:
    run_dir = Path(tempfile.mkdtemp(prefix="opendocs-perf-run-"))
    path = run_dir / src.name
    shutil.copy(src, path)
    bench = Bench(path, chrome)
    try:
        return bench.run(scenarios)
    finally:
        bench.close()
        shutil.rmtree(run_dir, ignore_errors=True)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opts = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    what = args[0] if args else "50"
    fmts = {"both": ["hwpx", "hwp"]}.get(args[1] if len(args) > 1 else "hwpx", [args[1] if len(args) > 1 else "hwpx"])
    scenarios = tuple(opts["only"].split(",")) if "only" in opts else ALL
    work = Path(opts["work"]) if "work" in opts else Path(tempfile.mkdtemp(prefix="opendocs-perf-"))
    work.mkdir(parents=True, exist_ok=True)
    from perf_heavy import CASES
    names = list(CASES) if what == "all" else [what]
    result = {}
    chrome = Chrome(1280, 900)
    try:
        for name in names:
            for fmt in fmts:
                key = f"{name}.{fmt}"
                print("...", key, file=sys.stderr, flush=True)
                try:
                    result[key] = run_one(make_doc(work, name if not name.isdigit() else int(name), fmt), scenarios, chrome)
                except Exception as exc:  # noqa: BLE001
                    result[key] = {"error": str(exc)[:300]}
                    chrome.close()
                    chrome = Chrome(1280, 900)
                if "out" in opts:
                    Path(opts["out"]).write_text(json.dumps(result, ensure_ascii=False, indent=1))
    finally:
        chrome.close()
    if "json" in opts or "out" not in opts and len(result) == 1:
        print(json.dumps(next(iter(result.values())) if len(result) == 1 else result, ensure_ascii=False, indent=1))
    print(summary(result), file=sys.stderr)


if __name__ == "__main__":
    # a run outside pytest must not leave autosave copies or recent files in the user's cache
    os.environ.setdefault("OPENDOCS_HWP_CACHE", tempfile.mkdtemp(prefix="opendocs-cache-"))
    main()
