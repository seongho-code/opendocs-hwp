"""The formula language of the table 계산식 (static/js/formula.js), run with node (skipped without it)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

node = shutil.which("node")


@pytest.mark.skipif(node is None, reason="node is not installed")
def test_formula_language():
    run = subprocess.run([node, str(Path(__file__).with_name("formula_check.mjs"))], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.strip().splitlines()[-1])
    r, f = out["results"], out["fmt"]
    assert (r["sum"], r["mul"], r["prec"], r["neg"], r["avgAbove"], r["max"], r["min"]) == (25, 600, 19, 10, 11.25, 30, -7)
    assert r["divZero"].startswith("!") and r["badFn"].startswith("!") and r["syntax"].startswith("!")
    assert r["semicolon"] == 30 and r["pow"] == 1024 and r["pct"] == 5
    assert (f["plain"], f["comma"], f["fixed"], f["zero"]) == ("1234.5", "1,234,567.891", "1,234.50", "3")
    assert f["cmd"] == "=SUM(A1:A3);#,##0.00" and f["back"]["format"] == {"comma": True, "decimals": 2}
    assert f["refs"] == ["A1", "B2", "C3"] and f["names"] == ["A", "Z", "AA", "ZZ"]
    assert f["shownErr"] == {"text": "#0으로 나눔", "error": True}
