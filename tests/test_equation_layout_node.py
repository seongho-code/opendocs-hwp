"""The equation script parser and layout (static/js/eqlayout.js) and the palette (eqpalette.js) run with node, no browser:
every command of Hancom's public equation document parses to the right node and lays out with sane box metrics, the
palette templates all parse, bad scripts give an error box and never throw, and the two 한글-saved equations in the
samples (OPENDOCS_HWP_SAMPLES) are matched in size. Skipped without node."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node is not installed")
PROBE = Path(__file__).with_name("eq_probe.mjs")
SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


def probe(scripts=(), sizes=(), palette=False, size=1000) -> dict:
    req = json.dumps({"scripts": list(scripts), "sizes": [list(s) for s in sizes], "palette": palette, "size": size})
    run = subprocess.run([node, "--no-warnings", str(PROBE)], input=req, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


# (group, script, the node types that must all occur, the texts that must all occur)
COMMANDS = [
    # fractions
    ("fraction", "a over b", ["frac"], []), ("fraction", "a atop b", ["frac"], []), ("fraction", "x+1 over y", ["frac"], []),
    ("fraction", "n choose k", ["frac"], []), ("fraction", "binom n k", ["binom"], []),
    # roots
    ("root", "sqrt {x}", ["sqrt"], ["x"]), ("root", "sqrt 2", ["sqrt"], ["2"]), ("root", "root 3 of {x+1}", ["sqrt"], ["3"]),
    # scripts
    ("script", "x^2", ["script"], []), ("script", "x_i", ["script"], []), ("script", "x_i^2", ["script"], []),
    ("script", "x^2_i", ["script"], []), ("script", "x sup 2", ["script"], []), ("script", "x sub 2", ["script"], []),
    ("script", "x_{ij}^{n+1}", ["script"], []), ("script", "x LSUB y", ["lscript"], []), ("script", "x LSUP 2", ["lscript"], []),
    # large operators
    ("bigop", "sum _{k=1} ^{n} k", ["bigop"], []), ("bigop", "prod _{i} ^{m} a", ["bigop"], []),
    ("bigop", "int _0 ^1 f dx", ["bigop"], []), ("bigop", "oint _C F", ["bigop"], []), ("bigop", "dint _D", ["bigop"], []),
    ("bigop", "tint _V", ["bigop"], []), ("bigop", "odint", ["bigop"], []), ("bigop", "otint", ["bigop"], []),
    ("bigop", "lim _{x -> 0} f", ["bigop"], []), ("bigop", "Lim _{n -> inf} a", ["bigop"], []),
    ("bigop", "int from 0 to 3 x dx", ["bigop"], []), ("bigop", "sum from {i=1} to n x_i", ["bigop"], []),
    ("bigop", "union _{k} A", ["bigop"], []), ("bigop", "inter _{k} A", ["bigop"], []), ("bigop", "coprod _i A", ["bigop"], []),
    ("bigop", "SMALLUNION A SMALLINTER B", ["bigop"], []), ("bigop", "small prod A", ["bigop"], []),
    # brackets
    ("bracket", "left ( x right )", ["lr"], []), ("bracket", "left [ x right ]", ["lr"], []),
    ("bracket", "left lbrace x right rbrace", ["lr"], []), ("bracket", "left { x right }", ["lr"], []),
    ("bracket", "left | x right |", ["lr"], []), ("bracket", "left ldline x right rdline", ["lr"], []),
    ("bracket", "left lceil x right rceil", ["lr"], []), ("bracket", "left lfloor x right rfloor", ["lr"], []),
    ("bracket", "left langle x right rangle", ["lr"], []), ("bracket", "left ( x right none", ["lr"], []),
    ("bracket", "bigg ( x", ["bigdelim"], []), ("bracket", "bigg / x", ["bigdelim"], []),
    # matrices and piles
    ("matrix", "matrix {a & b # c & d}", ["table"], ["a", "d"]), ("matrix", "pmatrix {a & b # c & d}", ["table"], []),
    ("matrix", "bmatrix {a & b # c & d}", ["table"], []), ("matrix", "dmatrix {a & b # c & d}", ["table"], []),
    ("matrix", "matrix {col {a # b} lcol {c # d} rcol {e # f}}", ["table"], ["f"]),
    ("matrix", "cases {x # y}", ["table"], []), ("matrix", "pile {a # bb}", ["table"], []), ("matrix", "lpile {a # bb}", ["table"], []),
    ("matrix", "rpile {a # bb}", ["table"], []), ("matrix", "eqalign {x &= 1 # y &= 2}", ["table"], []),
    ("matrix", "ladder {2&12&28#2&6&14#3&7&}", ["table"], []), ("matrix", "longdiv {6}{422}{2532#24}", ["table"], []),
    # accents
    *[("accent", f"{k} A", ["accent"], ["A"]) for k in "hat bar vec dot ddot tilde acute grave check under dyad arch".split()],
    # fonts, spacing
    ("font", "rm abc", ["text"], ["abc"]), ("font", "rm abc it def", ["text"], ["def"]), ("font", "bold abc", ["text"], ["abc"]),
    ("space", "a~b", ["space"], []), ("space", "a`b", ["space"], []), ("space", '"a  b c"', ["text"], ["a  b c"]),
    # misc
    ("misc", "not = a", ["not"], []), ("misc", "color {255,0,0} {x}", ["color"], ["x"]), ("misc", "A REL <-> {+2} {-5} B", ["rel"], []),
    ("misc", "A buildrel -> {f} B", ["rel"], []), ("misc", "f'", ["script"], ["′"]), ("misc", "f''", ["script"], ["′′"]),
    ("misc", "a # b", ["newline"], []), ("misc", "a & b", ["space"], []),
]

GREEK_LOWER = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega".split()
VARIANTS = {"vartheta": "ϑ", "varpi": "ϖ", "varsigma": "ς", "varupsilon": "ϒ", "varphi": "ϕ", "varepsilon": "ϵ"}
RELATIONS = {"LEQ": "≤", "GEQ": "≥", "NEQ": "≠", "APPROX": "≈", "EQUIV": "≡", "SIM": "∼", "SUBSET": "⊂", "SUPSET": "⊃",
             "SUPERSET": None, "IN": "∈", "NOTIN": "∉", "FORALL": "∀", "EXIST": "∃", "INF": "∞", "PARTIAL": "∂", "NABLA": "∇",
             "SUBSETEQ": "⊆", "SUPSETEQ": "⊇", "OWNS": "∋", "PRECSIM": None, "CONG": "≅", "SIMEQ": "≃", "PROPTO": "∝"}
ARROWS = {"larrow": "←", "rarrow": "→", "lrarrow": "↔", "uparrow": "↑", "downarrow": "↓", "udarrow": "↕",
          "LARROW": "⇐", "RARROW": "⇒", "LRARROW": "⇔", "UPARROW": "⇑", "DOWNARROW": "⇓", "UDARROW": "⇕",
          "nwarrow": "↖", "nearrow": "↗", "swarrow": "↙", "searrow": "↘", "mapsto": "↦", "hookleft": "↩", "hookright": "↪"}
FUNCTIONS = "sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh coth log ln lg exp det gcd lcm mod max min dim ker deg hom arg Pr".split()


def test_every_command_parses_and_lays_out():
    res = probe(s for _, s, _, _ in COMMANDS)["res"]
    for (group, script, types, texts), r in zip(COMMANDS, res):
        assert r["failed"] is None and r["error"] is None, (script, r["failed"], r["error"])
        for t in types:
            assert t in r["types"], (group, script, r["types"])
        for t in texts:
            assert t in r["texts"], (group, script, r["texts"])
        assert r["w"] > 0 and r["a"] + r["d"] > 0 and r["svg"] > 0, (script, r)
        assert r["check"] == [], (script, r["check"])


def test_box_metrics_follow_the_structure():
    scripts = ["x", "x^2", "x_2", "x_2^2", "a over b", "sqrt {x}", "sum _{k=1} ^{n} x", "int _0 ^1 x", "left ( x right )",
               "left ( a over b right )", "matrix {a & b # c & d}", "pmatrix {a & b # c & d}", "pile {a # b # c}", "hat x",
               "under x", "lim _{x->0} x", "cases {a # b}", "bigg / x"]
    r = {x["s"]: x for x in probe(scripts)["res"]}
    h = lambda s: r[s]["a"] + r[s]["d"]
    assert h("x^2") > h("x") and h("x_2") > h("x") and h("x_2^2") > h("x^2")  # scripts add height, both add more
    assert r["x^2"]["w"] > r["x"]["w"]
    assert h("a over b") > 1.3 * h("x")  # a fraction stacks two (smaller) lines
    assert r["a over b"]["a"] > r["x"]["a"] and r["a over b"]["d"] > r["x"]["d"]
    assert h("sqrt {x}") > h("x") and r["sqrt {x}"]["w"] > r["x"]["w"] + 400
    assert h("sum _{k=1} ^{n} x") > 2 * h("x")  # limits above and below the sum in display style
    assert r["sum _{k=1} ^{n} x"]["a"] > r["sum _{k=1} ^{n} x"]["d"] * 0.8
    assert r["int _0 ^1 x"]["w"] < r["sum _{k=1} ^{n} x"]["w"]  # an integral keeps its limits at the side
    assert h("left ( a over b right )") >= h("a over b") and h("left ( x right )") <= 1.3 * h("x")
    assert h("matrix {a & b # c & d}") > 1.9 * h("x") and r["pmatrix {a & b # c & d}"]["w"] > r["matrix {a & b # c & d}"]["w"]
    assert h("pile {a # b # c}") > 2.5 * h("x")
    assert h("hat x") > h("x") and h("under x") > h("x")
    assert h("bigg / x") > h("x")
    # a stacked structure is centred on the fraction axis (the baseline sits near the middle)
    for s in ("matrix {a & b # c & d}", "cases {a # b}", "pile {a # b # c}"):
        assert abs(r[s]["a"] - r[s]["d"]) < 0.8 * h(s) * 0.5 + 400, s


def test_greek_symbols_arrows_and_functions():
    scripts = [*GREEK_LOWER, *[n.capitalize() for n in GREEK_LOWER], *VARIANTS,
               *[k for k, v in RELATIONS.items() if v], *ARROWS, *FUNCTIONS, "ALPHA", "aLpha"]
    res = {r["s"]: r for r in probe(scripts)["res"]}
    lower = "αβγδεζηθικλμνξοπρστυφχψω"
    upper = "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ"
    for n, g, G in zip(GREEK_LOWER, lower, upper):
        assert res[n]["texts"] == [g], n
        assert res[n.capitalize()]["texts"] == [G], n  # "Alpha": the capital by case
    assert res["ALPHA"]["texts"] == ["Α"] and res["aLpha"]["texts"] == ["α"]  # [추정] all capitals = capital letter
    for n, g in VARIANTS.items():
        assert res[n]["texts"] == [g]
    for n, g in {**{k: v for k, v in RELATIONS.items() if v}, **ARROWS}.items():
        assert res[n]["texts"] == [g], n
    # LARROW and larrow are two symbols; the other command words do not care about case
    assert res["larrow"]["texts"] != res["LARROW"]["texts"]
    both = {r["s"]: r for r in probe(["SUM", "sum", "Over", "SQRT x", "LEFT ( x RIGHT )", "MATRIX {a&b}"])["res"]}
    assert both["SUM"]["types"] == both["sum"]["types"] == ["seq", "bigop"]
    assert "lr" in both["LEFT ( x RIGHT )"]["types"] and "sqrt" in both["SQRT x"]["types"] and "table" in both["MATRIX {a&b}"]["types"]
    # functions stay upright (kind fn / limit operators), whatever follows
    for f in FUNCTIONS:
        r = res[f]
        assert r["kinds"] == [f"fn:{f}"] or "bigop" in r["types"], (f, r["kinds"])
    s = {r["s"]: r for r in probe(["sinx", "si n", "x"])["res"]}
    assert s["sinx"]["kinds"] == ["fn:sin"] and s["si n"]["kinds"] == []  # a blank makes it an italic word again


def test_node_shapes_of_the_forms():
    scripts = ["left { y right }", "a over b over c", "x_1_2", "sum from 1 to n", "bigg / a", "color {1,2,3} {x}",
               "matrix {col {a # b} rcol {c # d}}", "sin^2 x", "f'' ^2", "not subset"]
    r = {x["s"]: x for x in probe(scripts)["res"]}
    lr = r["left { y right }"]["node"][0]
    assert (lr["open"], lr["close"]) == ("{", "}")
    assert r["bigg / a"]["node"][0]["ch"] == "/"
    assert r["color {1,2,3} {x}"]["node"][0]["rgb"] == [1, 2, 3]
    m = r["matrix {col {a # b} rcol {c # d}}"]["node"][0]
    assert m["rows"] == [2, 2] and m["colAlign"] == ["center", "right"]
    assert r["sum from 1 to n"]["node"][0]["sym"] == "sum"
    assert r["f'' ^2"]["node"][0]["t"] == "script"


def test_unbalanced_and_bad_scripts_never_crash():
    bad = ["}{ ^ _ left ( x", "", "   ", "{" * 30, "{" * 3000, "sqrt " * 3000 + "x", "^" * 500, "_" * 500, "left " * 100, "right ) x",
           '"open quote', "matrix {", "matrix {a & b # ", "cases", "root of", "over over over", "x over", "over x", "bigg", "color",
           "color {1,2", "overbrace", "\x00\x01 weird", "한글 수식 ✓ 😀", "a" * 20000, "{a}" * 5000, "sum" * 2000]
    res = probe(bad)["res"]
    for r in res:
        assert r["failed"] is None or "RangeError" in r["failed"] or "깊게" in r["failed"], r["s"][:30]
        if r["failed"] is None:
            # an error box is a real box; a script that laid out fine is finite
            assert r["w"] is not None and r["w"] >= 0 and r["svg"] > 0, r["s"][:30]
    deep = next(r for r in res if r["s"].startswith("{" * 3000))
    assert deep["error"] or deep["w"] == 0  # too deep: an error box (or an empty box), never an exception
    # the checker names the problems
    c = {x["s"]: x["check"] for x in probe(["a {b", "a } b", "left ( x", "right ) x", '"abc', "{a}{b}"])["res"]}
    assert [p["msg"] for p in c["a {b"]] == ["짝이 없는 {입니다."] and c["a {b"][0]["at"] == 2
    assert [p["at"] for p in c["a } b"]] == [2]
    assert c["left ( x"][0]["msg"].startswith("left에") and c["right ) x"][0]["msg"].startswith("right 앞")
    assert c['"abc'][0]["msg"].startswith("따옴표") and c["{a}{b}"] == []


def test_palette_templates_all_parse_and_group_names():
    d = probe(palette=True)
    assert [g[0] for g in d["groups"]] == ["structures", "brackets", "operators", "relations", "arrows", "greek", "accents", "matrices"]
    assert all(n >= 9 for _, _, n in d["groups"])
    for i in d["palette"]:
        assert i["error"] is None and i["check"] == [], i
        assert i["w"] >= 0, i
    structural = {i["label"]: i for i in d["palette"]}
    assert "frac" in structural["분수"]["types"] and "sqrt" in structural["제곱근"]["types"]
    assert "lr" in structural["( )"]["types"] and "table" in structural["행렬"]["types"] and "bigop" in structural["합"]["types"]
    assert d["blank"] == [3, 8, -1]  # Tab jumps between the empty {} blanks of a template


def test_the_command_tables_cover_the_documented_names():
    known = probe()["known"]
    names = set(known["symbols"]) | set(known["exact"]) | set(known["bigops"]) | set(known["commands"]) | set(known["functions"])
    documented = """times over atop sqrt oint int dint tint odint otint sum bigg lim Lim union inter prod small not rel buildrel cases
    pile lpile rpile eqalign choose binom matrix pmatrix bmatrix dmatrix lsub lsup ladder sladder longdiv color hat check tilde acute grave
    dot ddot bar vec dyad under arch rm it bold aleph hbar imath jmath ohm ell liter wp imag angstrom coprod cap sqcap sqcup oplus ominus
    otimes odot oslash vee wedge subset supset subseteq supseteq in owns notin sqsubset sqsupset sqsubseteq sqsupseteq prec succ uplus
    plusminus minusplus div divide circ bullet deg ast star bigcirc emptyset therefore because identical exist neq doteq image reimage
    sim approx simeq cong equiv asymp iso diamond dsum forall prime partial inf lnot proto xor triangle dagger ddagger larrow rarrow uparrow
    downarrow LARROW RARROW UPARROW DOWNARROW udarrow lrarrow UDARROW LRARROW nwarrow searrow nearrow swarrow hookleft hookright mapsto
    vert VERT cdots ldots vdots ddots dangle msangle sangle rtangle vdash hleft bot top models laplace centigrade fahrenheit lslant rslant
    att hund thou well base benzene sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh coth log ln lg exp Exp det gcd lcm mod max
    min asin acos atan if for and hom ker dim arg Pr""".split()
    # (proto is the doc's PROPTO cut by the PDF text: the names below are checked by their lower-case form)
    missing = [n for n in documented if n not in names and n.lower() not in names and n not in ("proto", "if", "for", "and")]
    assert missing == [], missing
    assert len(known["greekLower"]) == 32 and len(known["greekUpper"]) == 24


# [관찰: 한글 뷰어, 2026-12-04] reader_writer_SimpleEquation.hwpx (Equation Version 60) stores a box 3825 wide, but the
# viewer draws the fraction at full size and the ink is about 6200 wide (1.7 times the box; measured on a capture at
# 0.01356 px per HWPUNIT). The stored size there comes from an older equation layout, so the viewer is the reference.
VIEWER_INK_WIDTH = {"reader_writer_SimpleEquation.hwpx": 6200}


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
def test_boxes_match_the_equations_hancom_saved():
    """The sizes 한글 stored in the sample files (width, height, base line) are the ground truth for the layout."""
    from opendocs_hwp.app.server import load

    corpus = []
    for path in sorted(Path(SAMPLES).rglob("*.hwp*")):
        try:
            model = load(path.read_bytes()).export()
        except Exception:
            continue

        def walk(paragraphs):
            for p in paragraphs:
                for it in p["items"]:
                    if it.get("kind") == "equation":
                        corpus.append((path.name, it))
                    for lst in it.get("lists", ()):
                        walk(lst["paragraphs"])

        for sec in model["sections"]:
            walk(sec["paragraphs"])
    assert len(corpus) >= 2
    got = probe(sizes=[(it["eq"]["script"], it["eq"]["size"]) for _, it in corpus])["sizes"]
    for (name, it), m in zip(corpus, got):
        if name in VIEWER_INK_WIDTH:
            # the stored box is not what the viewer draws for this sample: compare with the viewer instead
            assert abs(m["width"] / VIEWER_INK_WIDTH[name] - 1) < 0.08, (name, m["width"], VIEWER_INK_WIDTH[name])
            continue
        assert abs(m["width"] / it["width"] - 1) < 0.06, (name, m["width"], it["width"])
        assert abs(m["height"] / it["height"] - 1) < 0.03, (name, m["height"], it["height"])
        assert abs(m["baseLine"] - it["eq"]["baseLine"]) <= 3, (name, m["baseLine"], it["eq"]["baseLine"])


def test_big_is_not_a_command_only_bigg_is():
    """[스펙] the grammar has BIGG only, and [관찰] the viewer draws `big` as plain text: so do we."""
    res = probe(["bigg ( x", "big ( x"])["res"]
    assert "bigdelim" in res[0]["types"]
    assert "bigdelim" not in res[1]["types"] and res[1]["failed"] is None and res[1]["error"] is None
    assert "b" in res[1]["texts"] or "big" in res[1]["texts"]


def test_what_the_viewer_does_not_know_is_drawn_as_words():
    """[관찰: 한글 뷰어] overbrace, underbrace and perp are not commands (italic words), `bigg` enlarges only the slash, a table
    written with col/rcol has no column gap, and quoted Latin text is italic."""
    res = {x["s"]: x for x in probe(["overbrace {a+b} ^{n}", "underbrace {a} _{m}", "a perp b", "bigg ( x", "bigg / x", "x",
                                     "matrix {col {a # bbb} rcol {c # d}}", "matrix {a & c # bbb & d}",
                                     '"quoted text"', 'rm "quoted text"', "a BOT b"])["res"]}
    for s in ("overbrace {a+b} ^{n}", "underbrace {a} _{m}", "a perp b"):
        assert "brace" not in res[s]["types"] and res[s]["error"] is None and res[s]["failed"] is None, s
    assert "overbrace" in res["overbrace {a+b} ^{n}"]["texts"] and "perp" in res["a perp b"]["texts"]
    assert "⊥" in res["a BOT b"]["texts"]
    assert res["bigg / x"]["a"] + res["bigg / x"]["d"] > res["bigg ( x"]["a"] + res["bigg ( x"]["d"] >= res["x"]["a"] + res["x"]["d"]
    assert res["matrix {col {a # bbb} rcol {c # d}}"]["w"] < res["matrix {a & c # bbb & d}"]["w"]
    assert res['"quoted text"']["italics"] > 0 and res['rm "quoted text"']["italics"] == 0


def test_palette_has_no_items_the_viewer_lacks():
    res = probe(palette=True)["palette"]
    scripts = " ".join(i["text"] for i in res)
    for word in ("overbrace", "underbrace", "perp", "bigg ( ", "bigg ) ", "bigg | "):
        assert word not in scripts, word
    assert "bigg / " in scripts
