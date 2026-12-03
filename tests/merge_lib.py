"""Templates and data for the mail merge tests: a letter with merge fields in text, in a table cell, next to a
picture and in a second section (optional), built through the adapters like the editor does."""

from __future__ import annotations

from itertools import count

from opendocs_hwp.app.server import load
from opendocs_hwp.hwpx.document import HwpxDocument

from test_hwp5_writer import png

_tmp = count(1)

PEOPLE = [
    ["이름", "회사", "금액"],
    ["홍길동", "한글상사", "1,200"],
    ["김영희", "나라무역", "3,400"],
    ["박철수", "푸른소프트", "560"],
]
CSV = "\n".join(",".join(chr(34) + c + chr(34) if "," in c else c for c in r) for r in PEOPLE) + "\n"


def new_field(name: str, cs: int = 0) -> list[dict]:
    """The three items of a new merge field: begin, the placeholder text and end."""
    tb, te = f"mm{next(_tmp)}", f"mm{next(_tmp)}"
    return [{"tmp": tb, "cs": cs, "kind": "fieldBegin", "fieldType": "MAILMERGE", "name": name},
            {"t": "{{" + name + "}}", "cs": cs},
            {"tmp": te, "cs": cs, "kind": "fieldEnd", "begin": tb}]


def text_items(p: dict) -> str:
    return "".join(it.get("t", "") for it in p["items"] if "t" in it)


def put_field(p: dict, name: str, after: str | None = None) -> None:
    """Add a merge field to the paragraph: at the end, or right after the text ``after``."""
    cs = next((it["cs"] for it in p["items"] if "t" in it), p.get("ecs", 0))
    items, out, done = p["items"], [], False
    for it in items:
        if after is not None and not done and "t" in it and after in it["t"]:
            at = it["t"].index(after) + len(after)
            out.append({**it, "t": it["t"][:at]})
            out += new_field(name, it["cs"])
            if it["t"][at:]:
                out.append({**it, "t": it["t"][at:]})
            done = True
        else:
            out.append(it)
    if not done:
        out += new_field(name, cs)
    p["items"] = out


def make_template(path, *, hwp: bool = False, sections: int = 1):
    """A letter: a greeting with {{이름}}, a picture, a table whose cells hold {{회사}} and {{금액}}, a closing line.
    ``sections`` > 1 adds a second section with {{이름}} again (made by the editor's section break)."""
    doc = HwpxDocument()
    doc.add_paragraph("받는 분: ")
    doc.add_picture(png(40, 20))
    doc.add_table(2, 2, data=[["회사", ""], ["금액", ""]])
    doc.add_paragraph("위와 같이 청구합니다.")
    data = doc.to_hwp_bytes() if hwp else doc.to_bytes()
    ad = load(data)
    model = ad.export()
    paras = model["sections"][0]["paragraphs"]
    put_field(next(p for p in paras if "받는 분" in text_items(p)), "이름")
    put_field(paras[-1], "이름", after="위와 같이")
    table = next(it for p in paras for it in p["items"] if "t" not in it and it.get("kind") == "table")
    for cell in table["lists"]:
        label = text_items(cell["paragraphs"][0])
        if (cell["row"], cell["col"]) == (0, 1):
            put_field(cell["paragraphs"][0], "회사")
        elif (cell["row"], cell["col"]) == (1, 1):
            put_field(cell["paragraphs"][0], "금액")
        del label
    ad.apply(model)
    out = ad.to_bytes()
    if sections > 1:
        ad = load(out)
        model = ad.export()
        first = model["sections"][0]["paragraphs"][0]
        secd = next(it for it in first["items"] if "t" not in it and it.get("kind") == "secd")
        para = {"tmp": "ns-p", "ps": 0, "st": 0, "pageBreak": False, "columnBreak": False, "ecs": 0,
                "items": [{"tmp": "ns-d", "cs": 0, "kind": "secd", "from": secd["c"]},
                          {"t": "둘째 구역: ", "cs": 0}]}
        put_field(para, "이름")
        model["sections"].append({"tmp": "ns", "page": dict(model["sections"][0]["page"]), "paragraphs": [para]})
        ad.apply(model)
        out = ad.to_bytes()
    path.write_bytes(out)
    return out
