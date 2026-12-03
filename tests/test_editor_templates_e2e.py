"""문서마당 in the browser: the gallery, a new document from a template in both formats, editing and saving it, and the user's
own templates (save, list, delete). Skipped when Chrome is not installed."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome
from opendocs_hwp.app import templates as TPL
from opendocs_hwp.app.server import load
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_objects2_e2e import read_back

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def open_gallery(chrome) -> None:
    chrome.js("registry.run('file.templates'); 1")
    chrome.wait("!!document.querySelector('#tpl-dialog .tpl-card')")


def make_from(chrome, tid: str, fmt: str) -> None:
    chrome.js(f"(() => {{ const s = document.querySelector('#tpl-format'); s.value = '{fmt}'; s.dispatchEvent(new Event('change', {{bubbles: true}})); }})()")
    chrome.js(f"document.querySelector('.tpl-card[data-id=\"{tid}\"]').click(); 1")
    chrome.js("document.querySelector('#tpl-make').click(); 1")
    chrome.wait("!document.querySelector('#tpl-dialog')")
    chrome.wait("!registry.app.info().path && registry.app.info().name !== 'start.hwpx' && editor.layout.pages.length > 0")


def test_the_gallery_lists_categories_and_thumbnails(server, chrome, tmp_path):  # noqa: F811
    Page(chrome, server, sample(tmp_path / "a.hwpx"))
    open_gallery(chrome)
    ids = chrome.js("[...document.querySelectorAll('#tpl-dialog .tpl-card')].map(c => c.dataset.id)")
    assert sorted(ids) == sorted(t[0] for t in TPL.TEMPLATES)
    cats = chrome.js("[...document.querySelectorAll('#tpl-cats li')].map(b => b.textContent)")
    assert cats[0] == "전체" and cats[-1] == "내 문서마당" and set(TPL.CATEGORIES) <= set(cats)
    chrome.js("document.querySelectorAll('#tpl-cats li')[1].click(); 1")
    some = chrome.js("[...document.querySelectorAll('#tpl-dialog .tpl-card')].length")
    assert 0 < some < len(ids)
    chrome.js("document.querySelectorAll('#tpl-cats li')[0].click(); 1")
    chrome.wait("document.querySelectorAll('#tpl-dialog .tpl-card svg').length >= 3")
    chrome.js("document.querySelector('#tpl-close').click(); 1")
    assert chrome.js("!document.querySelector('#tpl-dialog')")
    assert Page(chrome, server, sample(tmp_path / "b.hwpx")).errors() == []


@FORMATS
@pytest.mark.parametrize("tid", [t[0] for t in TPL.TEMPLATES])
def test_every_template_opens_edits_and_saves(server, chrome, tmp_path, hwp, tid):  # noqa: F811
    Page(chrome, server, sample(tmp_path / "start.hwpx"))
    open_gallery(chrome)
    make_from(chrome, tid, "hwp" if hwp else "hwpx")
    assert chrome.js("editor.docInfo?.path ?? null") in (None, "")
    assert chrome.js("registry.app.info().format") == ("hwp" if hwp else "hwpx")
    fields = chrome.js("""(() => { let n = 0; const walk = ps => { for (const p of ps) for (const it of p.items) {
      if (it.kind === 'fieldBegin') n++; for (const l of it.lists || []) walk(l.paragraphs); } };
      for (const s of editor.doc.sections) walk(s.paragraphs); return n; })()""")
    assert fields >= 1
    # type into the document, then save it as a file
    chrome.js("editor.setSel({list: 's0', para: 1, off: 0}); 1")
    chrome.type("추가")
    out = tmp_path / f"{tid}.{'hwp' if hwp else 'hwpx'}"
    chrome.js(f"""(async () => {{ window.__saved = undefined; const r = await fetch('/api/doc/' + editor.docId + '/save', {{method: 'POST',
      headers: {{'X-OpenDocs-Token': sessionStorage.getItem('opendocs-token'), 'Content-Type': 'application/json'}},
      body: JSON.stringify({{model: editor.serialize(), path: {json.dumps(str(out))}}})}}); window.__saved = r.status + " " + (r.ok ? "" : JSON.stringify(await r.json())); }})(); 1""")
    chrome.wait("window.__saved !== undefined")
    status = chrome.js("window.__saved")
    assert status.startswith("200"), status
    status = 200
    assert status == 200
    got = read_back(out, hwp)
    assert any("추가" in i.get("t", "") for p in got["sections"][0]["paragraphs"][1:2] for i in p["items"])
    assert load(out.read_bytes()).export()["sections"]


def test_save_as_a_user_template_list_open_and_delete(server, chrome, tmp_path):  # noqa: F811
    Page(chrome, server, sample(tmp_path / "mine.hwpx"))
    chrome.js("registry.run('file.templateSave'); 1")
    chrome.wait("!!document.querySelector('#tpl-save-name')")
    chrome.js("document.querySelector('#tpl-save-name').value = '내 양식'; 1")
    chrome.js("document.querySelector('#tpl-save-ok').click(); 1")
    chrome.wait("!document.querySelector('#tpl-save-dialog')")
    assert [t["name"] for t in TPL.user_list()] == ["내 양식"]
    open_gallery(chrome)
    chrome.js("[...document.querySelectorAll('#tpl-cats li')].find(b => b.textContent === '내 문서마당').click(); 1")
    chrome.wait("document.querySelectorAll('#tpl-dialog .tpl-card').length >= 1")
    chrome.js("document.querySelector('#tpl-dialog .tpl-card').click(); 1")
    chrome.js("document.querySelector('#tpl-make').click(); 1")
    chrome.wait("!document.querySelector('#tpl-dialog')")
    assert "첫 문단" in chrome.js("editor.doc.sections[0].paragraphs.map(p => p.items.map(i => i.t ?? '').join('')).join('|')")
    open_gallery(chrome)
    chrome.js("[...document.querySelectorAll('#tpl-cats li')].find(b => b.textContent === '내 문서마당').click(); 1")
    chrome.js("document.querySelector('#tpl-dialog .tpl-card').click(); 1")
    chrome.js("window.confirm = () => true; document.querySelector('#tpl-delete').click(); 1")
    chrome.wait("true")
    for _ in range(30):
        if not TPL.user_list():
            break
        chrome.wait("true")
    assert TPL.user_list() == []
    chrome.js("document.querySelector('#tpl-close')?.click(); 1")
