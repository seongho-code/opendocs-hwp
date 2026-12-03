"""Picture adjustments, picture effects and the page background picture / watermark in the browser (headless Chrome):
the 그림 속성 dialog, the SVG filters the picture is drawn with, the 쪽 테두리/배경 배경 그림 tab and the 쪽 > 워터마크
command; saved files are read back in both formats. Skipped when Chrome is not installed."""

from __future__ import annotations

import base64

import pytest

from cdp import find_chrome

from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_objects2_e2e import picture_file, read_back, select_picture, the_picture
from test_editor_pagesetup_e2e import click, set_field
from test_editor_pictures import pictures_of
from test_editor_styles_e2e import check_field, close, open_dialog, tab
from test_hwp5_writer import png

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def open_props(chrome) -> None:
    chrome.key("Enter", alt=True)
    chrome.wait("!!document.querySelector('#object-dialog')")


def ok(chrome) -> None:
    click(chrome, "#object-dialog-ok")
    chrome.wait("!document.querySelector('#object-dialog')")


def drawn(chrome) -> dict:
    """What the first picture of the first page is drawn with: the filters on its image and groups."""
    return chrome.js("""(() => {
      const svg = document.querySelector('.page svg.content');
      const imgs = [...svg.querySelectorAll('image')].filter(i => i.getAttribute('href').includes('/bin/'));
      const img = imgs.find(i => !i.closest('.picfx-refl'));
      const chain = [];
      for (let n = img; n && n !== svg; n = n.parentElement) chain.push(n);
      const attr = name => chain.map(n => n.getAttribute(name)).filter(Boolean);
      const ids = attr('filter').map(f => f.slice(5, -1));
      return {filters: ids.map(id => { const f = svg.querySelector('#' + CSS.escape(id));
        return f ? {id, html: f.innerHTML, adjust: f.dataset.adjust || null, fx: f.dataset.fx || null} : null; }),
        opacity: attr('opacity'), masks: attr('mask'), classes: chain.map(n => n.getAttribute('class')).filter(Boolean),
        reflections: svg.querySelectorAll('[data-reflection]').length, softMasks: svg.querySelectorAll('[data-soft]').length,
        images: [...svg.querySelectorAll('image')].filter(i => i.getAttribute('href').includes('/bin/')).length}; })()""")


def set_pic(chrome, **fields) -> None:
    for sel, value in fields.items():
        set_field(chrome, "#" + sel.replace("_", "-"), str(value))


def file_to_input(chrome, selector: str, data: bytes, name: str = "bg.png") -> None:
    b64 = base64.b64encode(data).decode()
    chrome.js(f"""(() => {{ const dt = new DataTransfer();
      dt.items.add(new File([Uint8Array.from(atob('{b64}'), c => c.charCodeAt(0))], '{name}', {{type: 'image/png'}}));
      const input = document.querySelector('{selector}'); input.files = dt.files; input.dispatchEvent(new Event('change', {{bubbles: true}})); }})(); 1""")


@FORMATS
def test_the_dialog_changes_the_drawing_and_the_file(server, chrome, tmp_path, hwp):  # noqa: F811
    path = picture_file(tmp_path, hwp)
    page = Page(chrome, server, path)
    pic = select_picture(page)
    before = drawn(chrome)
    assert before["filters"] == [] and before["opacity"] == []

    open_props(chrome)
    assert chrome.js("document.querySelector('#od-pic-effect').value") == "REAL_PIC"
    set_pic(chrome, od_pic_effect="GRAY_SCALE", od_pic_bright="50", od_pic_contrast="-20", od_pic_alpha="50")
    ok(chrome)
    d = drawn(chrome)
    assert len(d["filters"]) == 1 and d["filters"][0]["adjust"] == "GRAY_SCALE:50:-20"
    assert "saturate" in d["filters"][0]["html"] and "feComponentTransfer" in d["filters"][0]["html"]
    assert d["opacity"] == ["0.5"]
    item = chrome.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'picture')")
    assert (item["bright"], item["contrast"], item["effect"], item["alpha"]) == (50, -20, "GRAY_SCALE", 50)

    # black and white: the colour is thresholded
    open_props(chrome)
    set_pic(chrome, od_pic_effect="BLACK_WHITE", od_pic_alpha="0", od_pic_bright="0", od_pic_contrast="0")
    ok(chrome)
    d = drawn(chrome)
    assert "discrete" in d["filters"][0]["html"] and d["opacity"] == []

    # the 워터마크 choice sets the faded look (밝기 70, 대비 -70)
    open_props(chrome)
    set_pic(chrome, od_pic_effect="WATERMARK")
    assert chrome.js("[document.querySelector('#od-pic-bright').value, document.querySelector('#od-pic-contrast').value]") == ["70", "-70"]
    ok(chrome)
    item = chrome.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'picture')")
    assert (item["effect"], item["bright"], item["contrast"]) == ("REAL_PIC", 70, -70)
    assert drawn(chrome)["filters"][0]["adjust"] == "REAL_PIC:70:-70"

    # effects: shadow, glow, soft edge, reflection
    open_props(chrome)
    for kind in ("shadow", "glow", "softEdge", "reflection"):
        check_field(chrome, f"#od-fx-{kind}", True)
    set_pic(chrome, od_fx_shadow_distance="8", od_fx_glow_radius="9", od_fx_softEdge_radius="4")
    ok(chrome)
    d = drawn(chrome)
    assert any(f and f["fx"] == "shadow,glow" for f in d["filters"]) and d["reflections"] == 1 and d["softMasks"] == 1
    assert "feOffset" in "".join(f["html"] for f in d["filters"] if f and f["fx"])
    assert d["images"] == 2  # the reflection draws the picture a second time
    fx = chrome.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'picture').fx")
    assert fx["shadow"]["distance"] == 800 and fx["glow"]["radius"] == 900 and fx["softEdge"]["radius"] == 400
    assert set(fx) == {"shadow", "glow", "softEdge", "reflection"}

    page.save()
    assert page.errors() == []
    (saved,) = pictures_of(read_back(path, hwp))
    assert (saved["bright"], saved["contrast"], saved["effect"], saved["alpha"]) == (70, -70, "REAL_PIC", 0)
    assert set(saved["fx"]) == {"shadow", "glow", "softEdge", "reflection"} and saved["fx"]["glow"]["radius"] == 900
    assert saved["fx"]["shadow"] == fx["shadow"]

    # switch effects off again; an untouched dialog changes nothing
    open_props(chrome)
    ok(chrome)
    assert chrome.js("editor.dirty") is False
    open_props(chrome)
    for kind in ("shadow", "glow", "softEdge", "reflection"):
        check_field(chrome, f"#od-fx-{kind}", False)
    ok(chrome)
    d = drawn(chrome)
    assert d["reflections"] == 0 and d["softMasks"] == 0 and d["images"] == 1
    page.save()
    (saved,) = pictures_of(read_back(path, hwp))
    assert saved["fx"] == {}
    page.key("z", mod=True)  # undo brings the effects back in one step
    assert drawn(chrome)["reflections"] == 1
    assert page.errors() == []
    assert the_picture(page)["c"] == pic["c"]


@FORMATS
def test_a_page_background_picture_and_the_watermark(server, chrome, tmp_path, hwp):  # noqa: F811
    path = tmp_path / ("bg.hwp" if hwp else "bg.hwpx")
    sample(path, hwp=hwp)
    page = Page(chrome, server, path)
    open_dialog(chrome, "#pg-border", "#pageborder-dialog")
    tab(chrome, "pageborder-dialog", 2)
    assert chrome.js("document.querySelector('#pb-pic-none').checked") is True
    file_to_input(chrome, "#pb-pic-file", png(60, 30))
    chrome.wait("document.querySelector('#pb-pic-none').checked === false")
    set_field(chrome, "#pb-pic-mode", "TILE")
    set_field(chrome, "#pb-pic-effect", "WATERMARK")
    assert chrome.js("[document.querySelector('#pb-pic-bright').value, document.querySelector('#pb-pic-contrast').value]") == ["70", "-70"]
    click(chrome, "#pageborder-dialog-ok")
    close(chrome, "#pageborder-dialog")
    bf = chrome.js("editor.doc.sections[0].pageBorder.BOTH.borderFill")
    image = chrome.js(f"editor.doc.borderFills[{bf}].image")
    assert (image["mode"], image["bright"], image["contrast"], image["effect"], image["dim"]) == ("TILE", 70, -70, "REAL_PIC", [60, 30])
    # drawn as a tiled pattern with the watermark filter
    chrome.wait("!!document.querySelector('.page svg.content rect.fillimg')")
    info = chrome.js("""(() => { const svg = document.querySelector('.page svg.content');
      const r = svg.querySelector('rect.fillimg'); const id = r.getAttribute('fill').slice(5, -1);
      const pat = svg.querySelector('#' + CSS.escape(id)); const img = pat.querySelector('image');
      const f = svg.querySelector('#' + CSS.escape(img.getAttribute('filter').slice(5, -1)));
      return {mode: r.dataset.mode, w: pat.getAttribute('width'), h: pat.getAttribute('height'), adjust: f.dataset.adjust}; })()""")
    assert info == {"mode": "TILE", "w": "4500", "h": "2250", "adjust": "REAL_PIC:70:-70"}
    page.save()
    assert page.errors() == []
    got = read_back(path, hwp)
    gbf = got["sections"][0]["pageBorder"]["BOTH"]["borderFill"]
    saved = got["borderFills"][gbf]["image"]
    assert (saved["mode"], saved["bright"], saved["contrast"], saved["effect"]) == ("TILE", 70, -70, "REAL_PIC")

    # the dialog shows it again; 그림 없음 takes it away
    open_dialog(chrome, "#pg-border", "#pageborder-dialog")
    tab(chrome, "pageborder-dialog", 2)
    assert chrome.js("[document.querySelector('#pb-pic-none').checked, document.querySelector('#pb-pic-mode').value, document.querySelector('#pb-pic-effect').value]") == [False, "TILE", "WATERMARK"]
    check_field(chrome, "#pb-pic-none", True)
    click(chrome, "#pageborder-dialog-ok")
    close(chrome, "#pageborder-dialog")
    assert chrome.js("!!editor.doc.borderFills[editor.doc.sections[0].pageBorder.BOTH.borderFill].image") is False
    assert chrome.js("!!document.querySelector('.page svg.content .fillimg')") is False
    assert page.errors() == []


@FORMATS
def test_the_watermark_command(server, chrome, tmp_path, hwp):  # noqa: F811
    path = tmp_path / ("wm.hwp" if hwp else "wm.hwpx")
    sample(path, hwp=hwp)
    page = Page(chrome, server, path)
    assert chrome.js("registry.get('page.watermark').label") == "워터마크"
    assert chrome.js("registry.get('page.watermarkDel').enabled?.({editor, ts: {}}) ?? null") in (False, None)
    chrome.js("registry.run('page.watermark'); 1")
    chrome.wait("!!document.querySelector('#wm-file')")
    file_to_input(chrome, "#wm-file", png(80, 40), "mark.png")
    chrome.wait("!!document.querySelector('.page svg.content .fillimg')")
    bf = chrome.js("editor.doc.sections[0].pageBorder.BOTH.borderFill")
    image = chrome.js(f"editor.doc.borderFills[{bf}].image")
    assert (image["mode"], image["bright"], image["contrast"], image["effect"]) == ("CENTER", 70, -70, "REAL_PIC")
    for key in ("EVEN", "ODD"):
        assert chrome.js(f"editor.doc.sections[0].pageBorder.{key}.borderFill") == bf
    page.save()
    assert page.errors() == []
    got = read_back(path, hwp)
    assert got["borderFills"][got["sections"][0]["pageBorder"]["BOTH"]["borderFill"]]["image"]["bright"] == 70
    chrome.js("registry.run('page.watermarkDel'); 1")
    chrome.wait("!document.querySelector('.page svg.content .fillimg')")
    page.save()
    got = read_back(path, hwp)
    assert not got["borderFills"][got["sections"][0]["pageBorder"]["BOTH"]["borderFill"]].get("image")
