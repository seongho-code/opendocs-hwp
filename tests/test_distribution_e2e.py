"""보안 > 배포용 문서로 저장 in the browser (headless Chrome): the dialog, its fields, the written file, and the
editor opening that file read-only. Skipped when Chrome is not installed."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


def source(tmp_path, hwp: bool):
    doc = HwpxDocument()
    doc.add_paragraph("배포할 문서 첫 줄")
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]])
    path = tmp_path / ("src.hwp" if hwp else "src.hwpx")
    path.write_bytes(doc.to_hwp_bytes() if hwp else doc.to_bytes())
    return path


def fill(chrome, **v):
    chrome.js("registry.run('security.distribution'); 1")
    chrome.wait("!!document.querySelector('#dist-dialog')")
    chrome.js(f"""(() => {{ const v = {json.dumps(v)};
      for (const [id, key] of [['dist-path', 'path'], ['dist-pw', 'pw'], ['dist-pw2', 'pw2']])
        if (key in v) document.getElementById(id).value = v[key];
      for (const [id, key] of [['dist-noprint', 'noPrint'], ['dist-nocopy', 'noCopy']])
        if (key in v) document.getElementById(id).checked = v[key];
      document.getElementById('dist-dialog-ok').click(); }})()""")


@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_dialog_saves_a_new_distribution_file_and_keeps_the_document(server, chrome, tmp_path, hwp):
    path = source(tmp_path, hwp)
    before = path.read_bytes()
    Page(chrome, server, path)
    assert chrome.js("registry.isEnabled('security.distribution')")
    chrome.js("""(() => { const p = editor.doc.sections[0].paragraphs; editor.setSel(editor.firstPos('s0')); 1; })()""")
    target = tmp_path / "out.hwp"
    fill(chrome, path=str(target), pw="비번", pw2="비번", noPrint=True, noCopy=False)
    chrome.wait("!document.querySelector('#dist-dialog')")
    for _ in range(100):
        if target.exists():
            break
        chrome.js("1")
    chrome.wait("document.body.innerText.includes('배포용 문서로 저장했습니다')")
    data = target.read_bytes()
    assert [i for i in validate_hwp(data) if i.severity == "error"] == []
    info = HwpFile.open(data).distribution
    assert info.restricts_print and not info.restricts_copy and info.check_password("비번")
    assert "배포할 문서 첫 줄" in HwpFile.open(data).text
    assert path.read_bytes() == before
    assert chrome.js("editor.readOnly") is False  # still the ordinary document
    assert chrome.js("document.querySelector('#dist-dialog')") is None


def test_password_mismatch_and_bad_name_keep_the_dialog_open(server, chrome, tmp_path):
    path = source(tmp_path, False)
    Page(chrome, server, path)
    fill(chrome, path=str(tmp_path / "x.hwp"), pw="a", pw2="b")
    assert chrome.js("document.querySelector('#dist-dialog')") is not None
    assert "다릅니다" in chrome.js("document.querySelector('#dist-dialog-error').textContent")
    chrome.js("document.getElementById('dist-pw2').value = 'a'; document.getElementById('dist-path').value = '" + str(tmp_path / "x.hwpx") + "'; document.getElementById('dist-dialog-ok').click(); 1")
    assert ".hwp" in chrome.js("document.querySelector('#dist-dialog-error').textContent")
    chrome.js("document.getElementById('dist-dialog-cancel').click(); 1")
    chrome.wait("!document.querySelector('#dist-dialog')")
    assert not (tmp_path / "x.hwp").exists()


def test_editor_opens_the_result_read_only_and_cannot_distribute_again(server, chrome, tmp_path):
    path = source(tmp_path, False)
    Page(chrome, server, path)
    target = tmp_path / "locked.hwp"
    fill(chrome, path=str(target), noPrint=True, noCopy=True)
    chrome.wait("document.body.innerText.includes('배포용 문서로 저장했습니다')")
    Page(chrome, server, target)
    assert chrome.js("editor.readOnly") is True and chrome.js("editor.noCopy") is True and chrome.js("editor.noPrint") is True
    assert not chrome.js("registry.isEnabled('security.distribution')")
    assert any("배포할 문서" in t for t in Page(chrome, server, target).texts())
