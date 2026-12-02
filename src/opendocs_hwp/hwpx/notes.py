"""Footnotes (각주) and endnotes (미주).

A note is a control placed in the run right after the text it refers to. Its
body is a paragraph list whose first run starts with an ``hp:autoNum`` (the
number shown in the note area). Numbers are assigned in document order when
the file is written; 한글 renumbers them anyway when it lays out the page.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from .section import AutoNumber, ParagraphNode, RunNode, WriteContext, sub_list
from .xmlwriter import Element


@dataclass
class NoteNode:
    kind: str  # footnote | endnote
    paragraphs: list[ParagraphNode] = field(default_factory=list)

    def to_element(self, ctx: WriteContext) -> Element:
        if self.kind == "footnote":
            ctx.footnotes += 1
            number, tag, num_type = ctx.footnotes, "hp:footNote", "FOOTNOTE"
        else:
            ctx.endnotes += 1
            number, tag, num_type = ctx.endnotes, "hp:endNote", "ENDNOTE"

        paragraphs = list(self.paragraphs) or [ParagraphNode()]
        first = paragraphs[0]
        auto = AutoNumber(num_type, number, suffix=")")
        # A space separates the number from the note text ("1) 내용"), as in
        # a note typed in 한글; without it the text touches the number.
        if first.runs:
            head = first.runs[0]
            runs = [RunNode(head.char_pr_id, [auto, " ", *head.content]), *first.runs[1:]]
        else:
            runs = [RunNode(first.char_pr_id, [auto, " "])]
        # Serialize a copy so the document model is not changed by saving.
        paragraphs[0] = replace(first, runs=runs)

        note = Element(tag, {"number": number, "suffixChar": ord(")"), "instId": ctx.new_id()})
        note.append(sub_list(paragraphs, ctx))
        return Element("hp:ctrl", children=[note])
