"""Video objects in the browser (headless Chrome): 입력 > 동영상 넣기 (a local file and a web address, with and without a
poster, the limits shown and checked), the poster with a play symbol drawn in the page, playing in the <video> overlay
(its src is served with the right type; actual decoding is not relied on), the web video's address and link, and
saving to both formats. Skipped when Chrome is not installed."""

from __future__ import annotations

import base64

import pytest

from cdp import find_chrome

import video_lib
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_ole_e2e import oles, read_back, rect
from test_hwp5_writer import png

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
MP4 = video_lib.tiny_mp4()
VIDEOS = """(() => { const out = [];
  const walk = ps => { for (const p of ps) for (const it of p.items) { if (it.kind === 'ole' && it.video) out.push({c: it.c,
    width: it.width, height: it.height, inline: it.inline, video: it.video, src: it.src});
    for (const l of it.lists || []) walk(l.paragraphs); } };
  walk(editor.doc.sections[0].paragraphs); return out; })()"""


def videos(page: Page) -> list[dict]:
    return page.c.js(VIDEOS)


def put_file(page: Page, selector: str, name: str, data: bytes, mime: str) -> None:
    b64 = base64.b64encode(data).decode()
    page.c.js(f"""(() => {{ const bin = atob('{b64}'); const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const dt = new DataTransfer(); dt.items.add(new File([bytes], {name!r}, {{type: {mime!r}}}));
      const el = document.querySelector({selector!r}); el.files = dt.files; el.dispatchEvent(new Event('change', {{bubbles: true}})); }})()""")


def open_dialog(page: Page) -> None:
    page.click(*page.line_point("s0", 1, end=True))
    page.c.js("registry.run('insert.video')")
    page.c.wait("!!document.querySelector('#video-dialog[open]')")


def submit(page: Page, *, expect_closed: bool = True) -> None:
    page.c.js("document.querySelector('#video-dialog-ok').click()")
    if expect_closed:
        page.c.wait("!document.querySelector('#video-dialog[open]')")


def insert_local(page: Page, name: str = "clip.mp4", data: bytes = MP4, poster: bytes | None = None) -> None:
    open_dialog(page)
    put_file(page, "#vid-file", name, data, "video/mp4")
    if poster:
        put_file(page, "#vid-poster", "poster.png", poster, "image/png")
    submit(page)


def test_the_command_is_in_the_insert_menu_and_states_its_limits(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "m.hwpx"))
    assert chrome.js("registry.get('insert.video').menuLabel") == "동영상 넣기…"
    open_dialog(page)
    note = chrome.js("document.querySelector('#vid-note').textContent")
    assert "20.0 MB" in note and "mp4" in note and "wmv" in note
    assert chrome.js("document.querySelector('#vid-file').accept.includes('.mp4')")
    assert chrome.js("document.querySelector('#vid-url').disabled") is True
    chrome.js("document.querySelector('#vid-kind-web').click()")
    assert chrome.js("document.querySelector('#vid-url').disabled") is False
    assert chrome.js("document.querySelector('#vid-file').disabled") is True
    chrome.js("document.querySelector('#video-dialog-cancel').click()")
    assert page.errors() == []


def test_the_dialog_refuses_bad_input_before_uploading(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "b.hwpx"))
    open_dialog(page)
    submit(page, expect_closed=False)
    assert "동영상 파일을 고르세요" in chrome.js("document.querySelector('#vid-error').textContent")
    put_file(page, "#vid-file", "notes.txt", b"hello", "text/plain")
    submit(page, expect_closed=False)
    assert "mp4, webm, mov, avi, wmv" in chrome.js("document.querySelector('#vid-error').textContent")
    # too big (reported by the page from the size alone)
    chrome.js("""(() => { const f = new File([new Uint8Array(1)], 'big.mp4', {type: 'video/mp4'});
      Object.defineProperty(f, 'size', {value: 21 * 1048576});
      const dt = new DataTransfer(); dt.items.add(f); const el = document.querySelector('#vid-file'); el.files = dt.files; })()""")
    submit(page, expect_closed=False)
    assert "20.0 MB" in chrome.js("document.querySelector('#vid-error').textContent")
    # a file with a video name but other bytes: the server refuses it and the dialog says why
    put_file(page, "#vid-file", "fake.mp4", b"this is not a video at all", "video/mp4")
    submit(page, expect_closed=False)
    chrome.wait("document.querySelector('#vid-error').textContent.includes('only mp4')")
    assert chrome.js("!!document.querySelector('#video-dialog[open]')") and videos(page) == []
    # web address
    chrome.js("document.querySelector('#vid-kind-web').click()")
    chrome.js("document.querySelector('#vid-url').value = 'ftp://x'")
    submit(page, expect_closed=False)
    assert "http" in chrome.js("document.querySelector('#vid-error').textContent")
    chrome.js("document.querySelector('#video-dialog-cancel').click()")
    assert videos(page) == [] and page.errors() == []


@FORMATS
def test_a_local_video_is_inserted_drawn_played_and_saved(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("v.hwp" if hwp else "v.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    insert_local(page, poster=png(60, 34))
    (v,) = videos(page)
    assert v["video"]["type"] == "local" and v["inline"] and v["video"]["file"] == "v1" and v["video"]["poster"] == "u1"
    # the poster and a play symbol are drawn in the page
    chrome.wait("!!document.querySelector('.page svg.content g.video')")
    assert chrome.js("document.querySelector('.page svg.content g.video image') !== null")
    assert chrome.js("document.querySelector('.page svg.content g.video path').getAttribute('fill')") == "#fff"
    assert chrome.js("document.querySelector('#video-player-dialog')") is None

    # Enter on the selected video opens the player, whose <video> src is served as video/mp4 (ranged)
    page.key("Enter")
    chrome.wait("!!document.querySelector('#video-player-dialog[open] video#video-player')")
    src = chrome.js("document.querySelector('#video-player').src")
    assert "/api/doc/" in src and src.endswith(f"/bin/v1?t={server.session.token}")
    served = chrome.js("""(async () => { const r = await fetch(document.querySelector('#video-player').src, {headers: {Range: 'bytes=0-15'}});
      return [r.status, r.headers.get('content-type'), r.headers.get('content-range'), (await r.arrayBuffer()).byteLength]; })()""")
    assert served[0] == 206 and served[1] == "video/mp4" and served[2].startswith("bytes 0-15/") and served[3] == 16
    assert chrome.js("document.querySelector('#video-player').hasAttribute('controls')")
    chrome.js("document.querySelector('#video-player-close').click()")
    chrome.wait("!document.querySelector('#video-player-dialog')")

    page.save()
    assert page.errors() == []
    (saved,) = read_back(path, hwp)
    assert saved["video"]["type"] == "local" and saved["video"]["format"] == "mp4" and saved["inline"]


@FORMATS
def test_a_video_is_moved_resized_and_played_by_double_click(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("d.hwp" if hwp else "d.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    insert_local(page)
    (v,) = videos(page)
    chrome.js("editor.openObjectDialog()")
    chrome.wait("!!document.querySelector('#object-dialog')")
    chrome.js("""(() => { const i = document.querySelector('#od-inline'); i.checked = false; i.dispatchEvent(new Event('change', {bubbles: true}));
      document.querySelector('#object-dialog-ok').click(); })()""")
    chrome.wait("!document.querySelector('#object-dialog')")
    box = rect(page, v["c"])
    chrome.drag(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2, box["x"] + box["w"] / 2 + 40, box["y"] + box["h"] / 2 + 20)
    box = rect(page, v["c"])
    chrome.drag(box["x"] + box["w"], box["y"] + box["h"], box["x"] + box["w"] - 40, box["y"] + box["h"] - 20)
    (small,) = videos(page)
    assert not small["inline"] and small["width"] < v["width"]
    assert chrome.js("document.querySelectorAll('.overlay .rot-handle, .overlay .rot-stem').length") == 0
    page.save()
    (saved,) = read_back(path, hwp)
    assert (saved["width"], saved["height"]) == (small["width"], small["height"]) and not saved["inline"]
    # a saved video plays by double-click (not the properties dialog)
    box = rect(page, small["c"])
    x, y = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
    chrome.click(x, y)
    chrome.click(x, y, count=2)
    chrome.wait("!!document.querySelector('#video-player-dialog[open]')")
    assert chrome.js("document.querySelector('#object-dialog')") is None
    chrome.js("document.querySelector('#video-player-close').click()")
    assert page.errors() == []


@FORMATS
def test_a_web_video_shows_its_address_and_never_fetches_it(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("w.hwp" if hwp else "w.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    chrome.js("window.__requests = []; const f = window.fetch; window.fetch = (...a) => { window.__requests.push(String(a[0])); return f(...a); }")
    open_dialog(page)
    chrome.js("document.querySelector('#vid-kind-web').click()")
    chrome.js("document.querySelector('#vid-url').value = 'https://example.com/watch?v=1'")
    chrome.js("document.querySelector('#vid-inline').click()")  # floating
    submit(page)
    (v,) = videos(page)
    assert v["video"]["type"] == "web" and v["video"]["url"] == "https://example.com/watch?v=1" and not v["inline"]
    chrome.wait("!!document.querySelector('.page svg.content g.video[data-video=web]')")
    assert "웹 동영상" in chrome.js("document.querySelector('.page svg.content g.video text').textContent")
    chrome.js("editor.playVideo()")
    chrome.wait("!!document.querySelector('#video-player-dialog[open]')")
    assert chrome.js("document.querySelector('#video-player')") is None
    assert chrome.js("document.querySelector('#video-player-url').textContent") == "https://example.com/watch?v=1"
    a = chrome.js("(() => { const a = document.querySelector('#video-player-open'); return [a.href, a.target, a.rel]; })()")
    assert a == ["https://example.com/watch?v=1", "_blank", "noopener noreferrer"]
    requests = chrome.js("window.__requests")
    assert not any("example.com" in r for r in requests)  # the page never fetches a web video
    chrome.js("document.querySelector('#video-player-close').click()")
    page.save()
    assert page.errors() == []
    (saved,) = read_back(path, hwp)
    assert saved["video"]["type"] == "web" and saved["video"]["tag"] == "https://example.com/watch?v=1" and not saved["inline"]


def test_a_saved_video_is_read_back_and_plays_after_reopening(server, chrome, tmp_path):
    path = sample(tmp_path / "r.hwpx")
    page = Page(chrome, server, path)
    insert_local(page, poster=png(60, 34))
    page.save()
    again = Page(chrome, server, path)
    (v,) = videos(again)
    assert v["video"]["file"] and v["video"]["file"] != "v1" and v["video"]["format"] == "mp4"
    chrome.wait("!!document.querySelector('.page svg.content g.video image')")
    chrome.js(f"editor.selectObject({v['c']!r}); editor.playVideo()")
    chrome.wait("!!document.querySelector('#video-player-dialog[open] video')")
    served = chrome.js("""(async () => { const r = await fetch(document.querySelector('#video-player').src);
      return [r.status, r.headers.get('content-type'), (await r.arrayBuffer()).byteLength]; })()""")
    assert served[:2] == [200, "video/mp4"] and served[2] == len(MP4)
    chrome.js("document.querySelector('#video-player-close').click()")
    assert again.errors() == []
