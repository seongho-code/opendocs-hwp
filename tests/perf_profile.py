"""CPU profile of one scenario in the browser (CDP Profiler):

    PYTHONPATH=src:tests python tests/perf_profile.py <case|pages> <hwpx|hwp> <scenario> [--top=25]

scenario: scroll | typing | typing_cell | enter | paste | find | bold | open
Prints the functions with the most self time (ms) and the wall time of the scenario.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

from cdp import Chrome
from perf_bench import Bench, make_doc


def top_functions(profile: dict, n: int = 25) -> list[tuple[float, str]]:
    nodes = {x["id"]: x for x in profile["nodes"]}
    self_us: dict[int, float] = {}
    deltas = profile["timeDeltas"]
    for sample, dt in zip(profile["samples"], deltas):
        self_us[sample] = self_us.get(sample, 0) + dt
    by_name: dict[str, float] = {}
    for nid, us in self_us.items():
        cf = nodes[nid]["callFrame"]
        name = f"{cf['functionName'] or '(anon)'} {cf['url'].rsplit('/', 1)[-1]}:{cf['lineNumber'] + 1}"
        by_name[name] = by_name.get(name, 0) + us / 1000
    return sorted(((v, k) for k, v in by_name.items()), reverse=True)[:n]


def profile(bench: Bench, scenario: str, n: int = 25) -> list[tuple[float, str]]:
    c = bench.chrome
    spots = bench.out["pages"]
    mid = spots // 2
    *before, scenario = scenario.split("+")  # "paste+scroll": only the last one is profiled
    for name in before:
        {"typing": lambda: bench.typing(mid), "paste": lambda: bench.paste(mid), "enter": lambda: bench.enter_backspace(mid),
         "typing_cell": bench.typing_cell, "bold": bench.bold_undo, "scroll": bench.scroll}[name]()
    c.call("Profiler.enable")
    c.call("Profiler.setSamplingInterval", interval=200)
    c.call("Profiler.start")
    try:
        if scenario == "scroll":
            bench.scroll()
        elif scenario == "typing":
            bench.typing(mid)
        elif scenario == "typing_cell":
            bench.typing_cell()
        elif scenario == "enter":
            bench.enter_backspace(mid)
        elif scenario == "paste":
            bench.paste(mid)
        elif scenario == "find":
            bench.find_all()
        elif scenario == "bold":
            bench.bold_undo()
        elif scenario == "layout":
            bench.layout()
    finally:
        prof = c.call("Profiler.stop")["profile"]
    return top_functions(prof, n)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opts = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    what, fmt, scenario = args[0], args[1], args[2]
    work = Path(tempfile.mkdtemp(prefix="opendocs-perf-"))
    src = make_doc(work, int(what) if what.isdigit() else what, fmt)
    run = Path(tempfile.mkdtemp(prefix="opendocs-perf-run-"))
    path = run / src.name
    shutil.copy(src, path)
    bench = Bench(path)
    try:
        bench.open()
        print("open", {k: bench.out[k] for k in ("page_ready", "pages")})
        for ms, name in profile(bench, scenario, int(opts.get("top", 25))):
            print(f"{ms:9.1f}  {name}")
    finally:
        bench.close()
        shutil.rmtree(run, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("OPENDOCS_HWP_CACHE", tempfile.mkdtemp(prefix="opendocs-cache-"))
    main()
