"""Run one fuzz session from the command line (for reproducing a failure):

    PYTHONPATH=src python tests/fuzz_run.py syn1.hwpx 24 [-v]
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from fuzz_lib import all_sources  # noqa: E402
from test_fuzz_model import run_session  # noqa: E402

if __name__ == "__main__":
    name, seed = sys.argv[1], int(sys.argv[2])
    src = next(s for s in all_sources() if s[0] == name)
    out = run_session(*src[:1], src[1], src[2], seed)
    print("\n".join(out) or "ok")
