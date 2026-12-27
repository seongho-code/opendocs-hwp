"""전자 서명, 파일 지문 and 문서 스크립트 in the browser (headless Chrome): the notice at opening, 문서 정보 > 보안·서명 with the
signature value checked by WebCrypto (the key pair is made in the browser, nothing is stored), the question before a changed
signed document is saved, and the script dialog with its one-step removal. Skipped when Chrome is not installed."""

from __future__ import annotations

import base64
import json

import pytest

from cdp import find_chrome

from opendocs_hwp import docscripts as DS, history as H, signature as SIG
import signature_build as B
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_marks_e2e import closed, press

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
SIGN = """(async (kind, data) => {
  const alg = kind === 'RSA' ? {name: 'RSASSA-PKCS1-v1_5', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256'}
    : {name: 'ECDSA', namedCurve: 'P-256'};
  const pair = window.testPair || await crypto.subtle.generateKey(alg, true, ['sign', 'verify']);
  window.testPair = data ? null : pair;
  const b64 = buf => btoa(String.fromCharCode(...new Uint8Array(buf)));
  if (!data) return b64(await crypto.subtle.exportKey('spki', pair.publicKey));
  return b64(await crypto.subtle.sign(kind === 'RSA' ? alg : {name: 'ECDSA', hash: 'SHA-256'}, pair.privateKey,
    Uint8Array.from(atob(data), c => c.charCodeAt(0))));
})"""


def on_disk(path):
    c = H.open_bytes(path.read_bytes())
    return c.cfb if c.format == "hwp" else c.pkg


def signed_in_browser(chrome, server, tmp_path, kind: str) -> bytes:
    """A HWPX file signed with a key pair the browser makes for this test."""
    Page(chrome, server, write(tmp_path, "키.hwpx", B.document()))  # a secure context (http://127.0.0.1)
    spki = base64.b64decode(chrome.js(f"{SIGN}('{kind}')"))
    data = B.document()
    method = B.RSA_SHA256 if kind == "RSA" else "http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256"
    info = B.signed_info(data, method=method)
    value = base64.b64decode(chrome.js(f"{SIGN}('{kind}', '{base64.b64encode(B.to_be_signed(info)).decode()}')"))
    return B.with_part(data, B.SIG_PART, B.signature_xml(info, B.certificate(spki), value))


def write(tmp_path, name: str, data: bytes):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def security_text(chrome) -> str:
    chrome.js("registry.run('file.docinfo'); 1")
    chrome.wait("!!document.getElementById('di-sha256')")
    text = chrome.js("document.getElementById('di-security').innerText")
    press(chrome, "docinfo-dialog-cancel")
    closed(chrome, "docinfo-dialog")
    return text


@pytest.mark.parametrize("kind", ["RSA", "EC"])
def test_signature_value_is_checked_with_webcrypto(server, chrome, tmp_path, kind):
    data = signed_in_browser(chrome, server, tmp_path, kind)
    Page(chrome, server, write(tmp_path, "서명.hwpx", data))
    assert "전자 서명 정보가 있는 문서" in chrome.js("document.getElementById('doc-banner').textContent")
    text = security_text(chrome)
    assert "인증서의 공개 키와 맞습니다" in text and "서명한 때 그대로입니다" in text and "홍길동" in text
    assert "법적 효력을 판단하지 않습니다" in text
    from opendocs_hwp.hwpx.archive import HwpxPackage

    pkg = HwpxPackage.open(data)  # the same package with another signature value
    part = pkg.read(B.SIG_PART)
    at = part.index(b"<ds:SignatureValue>") + len(b"<ds:SignatureValue>")
    pkg.write(B.SIG_PART, part[:at] + (b"A" if part[at:at + 1] != b"A" else b"B") + part[at + 1:])
    Page(chrome, server, write(tmp_path, "틀림.hwpx", pkg.to_bytes()))
    assert "맞지 않습니다" in security_text(chrome)


@FORMATS
def test_saving_a_changed_signed_document_asks_first(server, chrome, tmp_path, hwp):
    path = write(tmp_path, "서명." + ("hwp" if hwp else "hwpx"), B.signed_hwp() if hwp else B.signed_hwpx())
    before = path.read_bytes()
    Page(chrome, server, path)
    chrome.js("registry.run('file.save'); 1")  # nothing changed: no question, and the file keeps its bytes
    chrome.wait("document.getElementById('toasts') ? document.getElementById('toasts').textContent.includes('저장') : document.body.innerText.includes('저장했습니다')")
    assert path.read_bytes() == before and chrome.js("!document.getElementById('signature-choice-dialog')")
    chrome.js("editor.setSel(editor.firstPos('s0')); editor.insertText('추가 '); 1")
    chrome.js("registry.run('file.save'); 1")
    chrome.wait("!!document.getElementById('signature-choice-dialog')")
    press(chrome, "signature-choice-cancel")
    closed(chrome, "signature-choice-dialog")
    assert path.read_bytes() == before and chrome.js("editor.dirty") is True
    chrome.js("registry.run('file.save'); 1")
    chrome.wait("!!document.getElementById('signature-choice-dialog')")
    press(chrome, "signature-choice-remove")
    chrome.wait("editor.dirty === false")
    assert not SIG.present(on_disk(path))
    assert "전자 서명" not in chrome.js("document.getElementById('doc-banner').textContent")


@FORMATS
def test_script_dialog_shows_text_and_removes_in_one_undo_step(server, chrome, tmp_path, hwp):
    path = write(tmp_path, "스크립트." + ("hwp" if hwp else "hwpx"), B.scripted_hwp() if hwp else B.scripted_hwpx())
    Page(chrome, server, path)
    assert "실행하지 않습니다" in chrome.js("document.getElementById('doc-banner').textContent")

    def open_dialog():
        chrome.js("registry.run('tools.scripts'); 1")
        chrome.wait("!!document.getElementById('script-dialog')")

    open_dialog()
    shown = chrome.js("[...document.querySelectorAll('#script-dialog pre')].map(p => p.textContent)")
    assert [t.replace("\r", "") for t in shown] == [t.replace("\r", "") for t in B.SCRIPT[:2]]
    assert chrome.js("document.querySelector('#script-dialog pre b')") is None  # shown as text, not as markup
    steps = chrome.js("editor.undoStack.length")
    press(chrome, "script-dialog-ok")
    closed(chrome, "script-dialog")
    assert chrome.js("editor.doc.script") is False and chrome.js("editor.undoStack.length") == steps + 1
    chrome.js("editor.undo(); 1")
    assert chrome.js("editor.doc.script") is True
    chrome.js("editor.redo(); 1")
    chrome.js("registry.run('file.save'); 1")
    chrome.wait("editor.dirty === false")
    assert not DS.has(on_disk(path))
    open_dialog()
    assert "스크립트를 지운" in chrome.js("document.getElementById('script-state').textContent")
    press(chrome, "script-dialog-cancel")
    closed(chrome, "script-dialog")
    chrome.js("editor.undo(); registry.run('file.save'); 1")
    chrome.wait("editor.dirty === false")
    assert DS.has(on_disk(path))


def test_read_only_document_offers_no_removal(server, chrome, tmp_path):
    Page(chrome, server, write(tmp_path, "읽기.hwpx", B.scripted_hwpx()))
    chrome.js("editor.readOnly = true; registry.run('tools.scripts'); 1")
    chrome.wait("!!document.getElementById('script-dialog')")
    assert chrome.js("document.getElementById('script-dialog-ok').textContent") == "닫기"
    press(chrome, "script-dialog-ok")
    closed(chrome, "script-dialog")
    assert chrome.js("editor.doc.script") is True


def test_history_last_document_text_in_the_dialog(server, chrome, tmp_path):
    from opendocs_hwp.hwpx.archive import HwpxPackage

    pkg = HwpxPackage.open(B.document())
    pkg.write("DocHistory/historylastdoc.hml",
              b'<HWPML><BODY><SECTION><P><TEXT><CHAR>&lt;i&gt; last</CHAR></TEXT></P></SECTION></BODY></HWPML>')
    Page(chrome, server, write(tmp_path, "이력.hwpx", pkg.to_bytes()))
    chrome.js("registry.run('file.history'); 1")
    chrome.wait("!!document.querySelector('#hist-list li.hist-item')")
    chrome.js("document.querySelector('#hist-list li.hist-item').click(); 1")
    chrome.wait("document.getElementById('hist-text').textContent.length > 0")
    assert chrome.js("document.getElementById('hist-text').textContent") == "<i> last"
    assert chrome.js("['hist-view','hist-open','hist-compare','hist-delete'].map(i => document.getElementById(i).disabled)") == [
        False, True, True, True]
