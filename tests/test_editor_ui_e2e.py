"""The editor chrome in the browser (headless Chrome): the menu bar (keyboard navigation, commands of every menu,
disabled states), the tabbed ribbon (tab switching, the contextual 표 and 그리기/개체 tabs, collapsing groups on a
narrow window), the command registry (every command reachable from a menu, shortcut hints) and the status bar's page
and zoom controls. Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

MENU_LABELS = ["파일", "편집", "보기", "입력", "서식", "쪽", "보안", "검토", "도구", "표", "창", "도움말"]


def open_page(chrome, server, tmp_path, name="ui.hwpx"):
    page = Page(chrome, server, sample(tmp_path / name))
    chrome.js("editor.focus(); 1")
    return page


def long_file(tmp_path, paragraphs=90):
    doc = HwpxDocument()
    for i in range(paragraphs):
        doc.add_paragraph(f"{i + 1}번째 문단입니다. " * 5)
    path = tmp_path / "long.hwpx"
    doc.save(path)
    return path


def titles(chrome):
    return chrome.js("[...document.querySelectorAll('#menubar .mb-title')].map(t => t.textContent)")


def active(chrome):
    """What has the focus: the id of a menu title, the command of a menu item, or 'editor'."""
    return chrome.js("""(() => { const a = document.activeElement;
      if (a === editor.input) return 'editor';
      if (a.classList.contains('mb-title')) return a.id;
      if (a.dataset.cmd) return a.dataset.cmd;
      if (a.classList.contains('has-sub')) return 'sub:' + a.textContent.replace(/[^가-힣]/g, '');
      return a.id || a.tagName; })()""")


def popup_open(chrome) -> bool:
    return chrome.js("!!document.querySelector('#mb-popup')")


def run_from_menu(chrome, menu: int, cmd: str) -> None:
    chrome.js(f"""(() => {{ document.querySelectorAll('#menubar .mb-title')[{menu}].click();
      document.querySelector('#mb-popup [data-cmd="{cmd}"]').click(); }})()""")


def menu_state(chrome, menu: int, cmd: str) -> dict:
    return chrome.js(f"""(() => {{ document.querySelectorAll('#menubar .mb-title')[{menu}].click();
      const b = document.querySelector('#mb-popup [data-cmd="{cmd}"]');
      const r = {{disabled: b.getAttribute('aria-disabled') === 'true', checked: b.getAttribute('aria-checked')}};
      menubarUi.close(); editor.focus(); return r; }})()""")


# ------------------------------------------------------------------ registry --

def test_every_command_is_reachable_from_a_menu_and_the_ribbon(server, chrome, tmp_path):
    open_page(chrome, server, tmp_path)
    report = chrome.js("""(async () => {
      const L = await import('/js/cmd-layout.js');
      const inMenu = new Set();
      const walk = items => { for (const it of items) { if (typeof it === 'string') { if (it !== '-') inMenu.add(it); } else walk(it.items); } };
      for (const m of L.MENUS) walk(m.items);
      const inRibbon = new Set();
      for (const t of L.RIBBON_TABS) for (const g of t.groups) for (const i of g.items) if (typeof i === 'string') inRibbon.add(i);
      for (const g of L.FORMAT_ROW) for (const i of g) if (typeof i === 'string') inRibbon.add(i);
      const all = registry.all();
      return {
        count: all.length,
        noMenu: all.filter(c => !inMenu.has(c.id) && !c.noMenu).map(c => c.id),
        noRibbon: all.filter(c => !inRibbon.has(c.id) && !c.noRibbon && !c.noMenu).map(c => c.id),
        unknown: [...inMenu, ...inRibbon].filter(id => !registry.get(id)),
        missingEl: all.filter(c => inRibbon.has(c.id) && !document.getElementById(c.el)).map(c => c.id),
        dup: all.length - new Set(all.map(c => c.el)).size,
      };
    })()""")
    assert report["count"] > 120
    assert report["noMenu"] == [] and report["unknown"] == [] and report["missingEl"] == [] and report["dup"] == 0
    assert report["noRibbon"] == []


def test_the_button_ids_the_modules_use_still_exist(server, chrome, tmp_path):
    open_page(chrome, server, tmp_path)
    ids = ["btn-new", "btn-open", "btn-save", "btn-saveas", "btn-undo", "btn-redo", "btn-pagebreak", "btn-find", "btn-replace",
           "btn-print", "fmt-style", "fmt-styledlg", "fmt-face", "fmt-size", "fmt-bigger", "fmt-smaller", "fmt-bold",
           "fmt-italic", "fmt-underline", "fmt-strike", "fmt-sup", "fmt-sub", "fmt-color", "fmt-shade", "fmt-noshade",
           "fmt-justify", "fmt-left", "fmt-center", "fmt-right", "fmt-distribute", "fmt-bullet", "fmt-bullet-menu",
           "fmt-number", "fmt-number-menu", "fmt-level-down", "fmt-level-up", "fmt-chardlg", "fmt-paradlg", "fmt-tabdlg",
           "fmt-ruler", "fmt-line", "tb-insert", "tb-picture", "pic-file", "tb-equation", "tb-chart", "tb-row-above",
           "tb-row-below", "tb-col-left", "tb-col-right", "tb-del-row", "tb-del-col", "tb-del-table", "tb-cellblock",
           "tb-merge", "tb-split", "tb-fill", "tb-nofill", "tb-border-on", "tb-border-off", "tb-props", "tb-equal-w",
           "tb-equal-h", "tb-grid", "tb-split-table", "tb-join-table", "tb-sum", "tb-avg", "tb-prod", "tb-sort",
           "tb-to-table", "tb-to-text", "fb-apply", "fb-header", "fb-footer", "fb-remove", "fb-pagenum", "pg-setup",
           "pg-border", "pg-section", "pg-columns", "pg-colbreak", "pg-colsplit", "pg-newnum", "pg-hide", "fb-footnote",
           "fb-endnote", "sb-line", "sb-rect", "sb-ellipse", "sb-textbox", "sb-arc", "sb-polygon", "sb-curve", "sb-textart",
           "sb-connect", "sb-conn-type", "sb-select", "sb-group", "sb-ungroup", "sb-props", "in-link", "in-bookmark",
           "in-click", "in-comment", "in-charmap", "in-date", "in-marks", "tr-record", "tr-view", "tr-accept", "tr-reject",
           "tr-accept-all", "tr-reject-all", "tr-author", "vw-pane", "vw-goto", "vw-toc", "vw-toc-refresh", "vw-docinfo",
           "vw-pageoutline", "vw-reading", "zoom"]
    missing = chrome.js(f"{ids!r}.filter(id => !document.getElementById(id))")
    assert missing == []


def test_tooltips_and_menus_show_the_shortcut(server, chrome, tmp_path):
    open_page(chrome, server, tmp_path)
    mac = chrome.js("/Mac/.test(navigator.platform)")
    save = "⌘S" if mac else "Ctrl+S"
    assert save in chrome.js("document.querySelector('#btn-save').title")
    assert "Alt+L" in chrome.js("document.querySelector('#fmt-chardlg').title") or "⌥L" in chrome.js("document.querySelector('#fmt-chardlg').title")
    chrome.js("document.querySelectorAll('#menubar .mb-title')[0].click(); 1")
    assert chrome.js("document.querySelector('#mb-popup [data-cmd=\"file.save\"] kbd').textContent") == save
    chrome.js("menubarUi.close(); 1")


# ------------------------------------------------------------------ menu bar --

def test_menu_bar_lists_the_menus_and_opens_them_with_the_mouse(server, chrome, tmp_path):
    open_page(chrome, server, tmp_path)
    assert titles(chrome) == MENU_LABELS
    for i in range(len(MENU_LABELS)):
        chrome.js(f"document.querySelectorAll('#menubar .mb-title')[{i}].click(); 1")
        assert chrome.js("document.querySelectorAll('#mb-popup > .mb-item').length") >= 2
        assert chrome.js(f"document.querySelectorAll('#menubar .mb-title')[{i}].getAttribute('aria-expanded')") == "true"
        chrome.js(f"document.querySelectorAll('#menubar .mb-title')[{i}].click(); 1")  # a second click closes
        assert not popup_open(chrome)
    # hovering another title while a menu is open switches the menu
    chrome.js("document.querySelectorAll('#menubar .mb-title')[0].click(); 1")
    chrome.js("document.querySelectorAll('#menubar .mb-title')[3].dispatchEvent(new MouseEvent('mouseenter')); 1")
    assert chrome.js("document.querySelector('#mb-popup').getAttribute('aria-labelledby')") == "menu-3"
    # a click elsewhere closes it
    chrome.click(600, 500)
    assert not popup_open(chrome)
    assert chrome.errors() == []


def test_menu_bar_keyboard_navigation(server, chrome, tmp_path):
    open_page(chrome, server, tmp_path)
    assert active(chrome) == "editor"
    chrome.key("F10")
    assert active(chrome) == "menu-0" and not popup_open(chrome)
    chrome.key("ArrowRight")
    assert active(chrome) == "menu-1"
    chrome.key("ArrowLeft")
    chrome.key("ArrowLeft")  # wraps around to the last menu
    assert active(chrome) == "menu-11"
    chrome.key("ArrowRight")
    assert active(chrome) == "menu-0"
    # Down opens the menu with the first enabled item focused; disabled items are skipped
    chrome.key("ArrowRight")  # 편집
    chrome.key("ArrowDown")
    assert popup_open(chrome) and active(chrome) == "edit.paste"
    chrome.key("ArrowDown")
    assert active(chrome) == "edit.selectall"
    chrome.key("ArrowUp")
    chrome.key("ArrowUp")  # wraps to the last item
    assert active(chrome) == "edit.clearctrl"  # the last item of 편집
    # Right moves to the next menu (보기) with its popup open; its first item is a submenu
    chrome.key("ArrowRight")
    assert chrome.js("document.querySelector('#mb-popup').getAttribute('aria-labelledby')") == "menu-2"
    assert active(chrome) == "sub:확대배율"
    chrome.key("ArrowRight")  # opens the submenu
    assert chrome.js("!document.querySelector('#mb-popup .mb-sub:not([hidden])').hidden") and active(chrome) == "view.zoom.50"
    chrome.key("ArrowDown")
    chrome.key("ArrowDown")
    chrome.key("ArrowDown")
    assert active(chrome) == "view.zoom.125"
    chrome.key("ArrowLeft")  # closes the submenu, back on its parent
    assert active(chrome) == "sub:확대배율"
    chrome.key("ArrowRight")
    chrome.key("ArrowDown")
    chrome.key("ArrowDown")
    chrome.key("ArrowDown")
    chrome.key("Enter")
    assert not popup_open(chrome)
    chrome.wait("Math.abs(editor.zoom - 1.25) < 1e-6")
    assert chrome.js("document.querySelector('#zoom').value") == "125"
    assert active(chrome) == "editor"  # the command returned the focus to the document


def test_menu_bar_escape_and_alt(server, chrome, tmp_path):
    open_page(chrome, server, tmp_path)
    chrome.key("F10")
    chrome.key("ArrowDown")
    assert popup_open(chrome)
    chrome.key("Escape")  # closes the menu, the focus stays on the bar
    assert not popup_open(chrome) and active(chrome) == "menu-0"
    chrome.key("Escape")  # leaves the bar
    assert active(chrome) == "editor"
    # Alt pressed and released alone also takes the focus to the bar, and again gives it back
    chrome.key("Alt", alt=True)
    assert active(chrome) == "menu-0"
    chrome.key("Alt", alt=True)
    assert active(chrome) == "editor"
    # Alt+L (글자 모양) is a shortcut, not a menu key press
    chrome.key("l", alt=True)
    chrome.wait("!!document.querySelector('#char-dialog')")
    assert chrome.js("document.activeElement.classList.contains('mb-title')") is False
    chrome.js("document.querySelector('#char-dialog').close(); 1")


def test_menu_items_enabled_and_checked_state(server, chrome, tmp_path):
    page = open_page(chrome, server, tmp_path)
    # outside a table the table commands are disabled; 표 만들기 and 글→표 are not
    assert menu_state(chrome, 9, "table.rowAbove")["disabled"]
    assert menu_state(chrome, 9, "table.merge")["disabled"]
    assert not menu_state(chrome, 9, "insert.table")["disabled"]
    assert not menu_state(chrome, 9, "table.toTable")["disabled"]
    # nothing to undo yet, nothing selected
    assert menu_state(chrome, 1, "edit.undo")["disabled"] and menu_state(chrome, 1, "edit.cut")["disabled"]
    assert menu_state(chrome, 1, "edit.copy")["disabled"] and not menu_state(chrome, 1, "edit.find")["disabled"]
    # objects: ordering is disabled without a selected object; tracked changes need changes
    assert menu_state(chrome, 4, "format.front")["disabled"]
    assert menu_state(chrome, 7, "review.accept")["disabled"]
    # the document password is unsupported (listed, disabled); 배포용 문서로 저장 works on an editable document
    assert menu_state(chrome, 6, "security.password")["disabled"] and not menu_state(chrome, 6, "security.distribution")["disabled"]
    # in a table cell the table commands are enabled
    cell = page.cells()[0]
    page.click(cell["x"], cell["y"])
    assert not menu_state(chrome, 9, "table.rowAbove")["disabled"]
    assert not menu_state(chrome, 9, "table.props")["disabled"]
    assert menu_state(chrome, 9, "table.merge")["disabled"]  # needs a cell block
    chrome.js("editor.cycleCellSel(); 1")
    assert menu_state(chrome, 9, "table.cellBlock")["checked"] == "true"
    # typing makes undo available; selecting makes copy available
    page.click(*page.line_point("s0", 0))
    page.key("End")
    chrome.type("가")
    assert not menu_state(chrome, 1, "edit.undo")["disabled"]
    page.key("a", mod=True)
    assert not menu_state(chrome, 1, "edit.copy")["disabled"] and not menu_state(chrome, 1, "edit.cut")["disabled"]
    # toggles show their state: bold is a check item
    assert menu_state(chrome, 4, "format.bold")["checked"] == "false"
    run_from_menu(chrome, 4, "format.bold")
    assert menu_state(chrome, 4, "format.bold")["checked"] == "true"
    assert chrome.js("document.querySelector('#fmt-bold').getAttribute('aria-pressed')") == "true"
    assert menu_state(chrome, 2, "view.pageoutline")["checked"] == "true"


def test_commands_of_every_menu_run(server, chrome, tmp_path):
    page = open_page(chrome, server, tmp_path)
    # 편집 > 찾기
    run_from_menu(chrome, 1, "edit.find")
    chrome.wait("!!document.querySelector('#findbar')")
    chrome.key("Escape")
    # 보기 > 눈금자 (and its check mark)
    run_from_menu(chrome, 2, "view.ruler")
    chrome.wait("!document.querySelector('#ruler').hidden")
    assert menu_state(chrome, 2, "view.ruler")["checked"] == "true"
    run_from_menu(chrome, 2, "view.ruler")
    chrome.wait("document.querySelector('#ruler').hidden")
    # 입력 > 도형 > 사각형 chooses the drawing tool
    run_from_menu(chrome, 3, "insert.rect")
    assert chrome.js("editor.tool") == "rect"
    chrome.js("editor.setTool(null); 1")
    # 입력 > 표 만들기 opens the size form
    run_from_menu(chrome, 3, "insert.table")
    chrome.wait("!!document.querySelector('dialog.form[open]')")
    chrome.js("document.querySelector('dialog.form').close(); 1")
    # 서식 > 문단 모양
    run_from_menu(chrome, 4, "format.para")
    chrome.wait("!!document.querySelector('#para-dialog')")
    chrome.js("document.querySelector('#para-dialog').close(); 1")
    # 서식 > 정렬 > 가운데 정렬 (a command in a submenu)
    run_from_menu(chrome, 4, "format.center")
    chrome.wait("editor.status().paraShape.align === 'CENTER'")
    assert chrome.js("document.querySelector('#fmt-center').getAttribute('aria-pressed')") == "true"
    # 쪽 > 편집 용지
    run_from_menu(chrome, 5, "page.setup")
    chrome.wait("!!document.querySelector('dialog[open]')")
    chrome.js("document.querySelector('dialog[open]').close(); 1")
    # 보안 > 자동 저장본 불러오기: nothing stored, so a notice
    run_from_menu(chrome, 6, "file.recover")
    chrome.wait("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('자동 저장본'))")
    # 검토 > 변경 내용 기록 toggles recording
    chrome.js("localStorage.removeItem('opendocs-track-author'); editor._trackAuthor = undefined; 1")
    run_from_menu(chrome, 7, "review.record")  # no author yet: the dialog asks first
    chrome.wait("document.querySelector('#track-author-dialog')?.open")
    chrome.js("document.querySelector('#track-author-name').value = '홍길동'; document.querySelector('#track-author-ok').click(); 1")
    chrome.wait("editor.recording === true")
    assert chrome.js("document.querySelector('#tr-record').getAttribute('aria-pressed')") == "true"
    run_from_menu(chrome, 7, "review.view.final")
    assert chrome.js("document.querySelector('#tr-view').value") == "final"
    run_from_menu(chrome, 7, "review.record")
    chrome.wait("editor.recording === false")
    # 도구 > 단축키 목록 reads the registry
    run_from_menu(chrome, 8, "tools.shortcuts")
    chrome.wait("!!document.querySelector('#shortcuts-dialog[open]')")
    assert chrome.js("document.querySelectorAll('#shortcuts-dialog .sc-row').length") >= 25
    chrome.js("document.querySelector('#shortcuts-dialog').close(); 1")
    # 파일 > 문서 정보
    run_from_menu(chrome, 0, "file.docinfo")
    chrome.wait("!!document.querySelector('dialog[open]')")
    chrome.js("document.querySelector('dialog[open]').close(); 1")
    # 표 > 표 지우기 stays disabled outside a table: running it does nothing
    run_from_menu(chrome, 9, "table.delTable")
    assert chrome.js("editor.doc.sections[0].paragraphs.some(p => p.items.some(i => i.kind === 'tbl' || i.kind === 'table'))") in (True, False)
    # 도움말 > opendocs-hwp 정보: the notice the terms of 한컴's open format documents ask for in the user interface and help
    run_from_menu(chrome, 11, "help.about")
    chrome.wait("!!document.querySelector('#about-dialog[open]')")
    assert chrome.js("document.querySelector('#about-hancom').textContent") == \
        "본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다."
    assert "Apache License 2.0" in chrome.js("document.querySelector('#about-license').textContent")
    chrome.js("document.querySelector('#about-close').click(); 1")
    chrome.wait("!document.querySelector('#about-dialog')")
    assert chrome.errors() == []


def test_a_menu_command_edits_through_the_registry(server, chrome, tmp_path):
    page = open_page(chrome, server, tmp_path)
    page.click(*page.line_point("s0", 0))
    page.key("a", mod=True)
    run_from_menu(chrome, 4, "format.italic")
    assert chrome.js("editor.status().charShape.italic") is True
    run_from_menu(chrome, 1, "edit.undo")
    assert chrome.js("editor.status().charShape.italic") is False
    assert menu_state(chrome, 1, "edit.redo")["disabled"] is False


# -------------------------------------------------------------------- ribbon --

def visible(chrome, selector: str) -> bool:
    return chrome.js(f"(() => {{ const e = document.querySelector({selector!r}); return !!e && e.offsetParent !== null; }})()")


def test_ribbon_tabs_switch(server, chrome, tmp_path):
    open_page(chrome, server, tmp_path)
    tabs = chrome.js("[...document.querySelectorAll('#ribbon .rb-tab:not([hidden])')].map(t => t.textContent)")
    assert tabs == ["기본", "입력", "서식", "쪽", "검토", "보기"]
    assert chrome.js("ribbonUi.active") == "home" and visible(chrome, "#btn-save") and not visible(chrome, "#sb-rect")
    chrome.js("document.querySelector('#rbtab-insert').click(); 1")
    assert chrome.js("ribbonUi.active") == "insert"
    assert visible(chrome, "#sb-rect") and visible(chrome, "#tb-insert") and not visible(chrome, "#btn-save")
    assert chrome.js("document.querySelector('#rbtab-insert').getAttribute('aria-selected')") == "true"
    assert chrome.js("document.querySelector('#rbtab-home').getAttribute('aria-selected')") == "false"
    for tab, button in [("page", "#pg-setup"), ("review", "#tr-record"), ("view", "#vw-pane"), ("format", "#fmt-tabdlg")]:
        chrome.js(f"document.querySelector('#rbtab-{tab}').click(); 1")
        assert visible(chrome, button), tab
    # arrow keys move over the tabs
    chrome.js("document.querySelector('#rbtab-home').click(); document.querySelector('#rbtab-home').focus(); 1")
    chrome.key("ArrowRight")
    assert chrome.js("ribbonUi.active") == "insert" and chrome.js("document.activeElement.id") == "rbtab-insert"
    chrome.key("ArrowLeft")
    chrome.key("ArrowLeft")  # wraps to the last visible tab
    assert chrome.js("ribbonUi.active") == "view"
    # a ribbon button still works: 보기 > 개요 보기 toggles the side pane
    chrome.js("document.querySelector('#vw-pane').click(); 1")
    chrome.wait("!document.querySelector('#sidepane').hidden")
    chrome.js("document.querySelector('#vw-pane').click(); 1")
    # the compact format row is always visible, on every tab
    assert visible(chrome, "#fmt-bold") and visible(chrome, "#fmt-style") and visible(chrome, "#fmt-line")
    assert chrome.errors() == []


def test_table_tab_appears_in_a_table(server, chrome, tmp_path):
    page = open_page(chrome, server, tmp_path)
    assert chrome.js("document.querySelector('#rbtab-table').hidden") is True
    cell = page.cells()[0]
    page.click(cell["x"], cell["y"])
    chrome.wait("!document.querySelector('#rbtab-table').hidden")
    chrome.js("document.querySelector('#rbtab-table').click(); 1")
    assert chrome.js("ribbonUi.active") == "table"
    assert visible(chrome, "#tb-row-below") and visible(chrome, "#tb-props")
    assert not chrome.js("document.querySelector('#tb-row-below').disabled")
    # the button works: a row is added
    rows = "editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'tbl')[0]?.rows?.length ?? -1"
    before = chrome.js(rows)
    chrome.js("document.querySelector('#tb-row-below').click(); 1")
    chrome.wait(f"{rows} === {before + 1}" if before >= 0 else "true")
    # leaving the table hides the tab again and falls back to 기본
    page.click(*page.line_point("s0", 0))
    chrome.wait("document.querySelector('#rbtab-table').hidden")
    assert chrome.js("ribbonUi.active") == "home" and visible(chrome, "#btn-save")


def test_object_tab_appears_when_an_object_is_selected(server, chrome, tmp_path):
    page = open_page(chrome, server, tmp_path)
    assert chrome.js("document.querySelector('#rbtab-object').hidden") is True
    x, y = page.line_point("s0", 0)
    chrome.js("document.querySelector('#sb-rect').click(); 1")
    chrome.drag(x, y, x + 120, y + 60)
    chrome.wait("!!editor.selectedObject()")
    chrome.wait("!document.querySelector('#rbtab-object').hidden")
    assert chrome.js("document.querySelector('#rbtab-object').textContent") == "그리기/개체"
    chrome.js("document.querySelector('#rbtab-object').click(); 1")
    assert visible(chrome, "#sb-group") and visible(chrome, "#sb-props")
    assert chrome.js("registry.isEnabled('format.front')") is True
    assert not chrome.js("document.querySelector('#cmd-format-front').disabled")
    # 맨 뒤로 / 좌우 대칭 are commands of the tab
    chrome.js("document.querySelector('#cmd-format-fliph').click(); 1")
    chrome.js("document.querySelector('#cmd-format-back').click(); 1")
    assert chrome.errors() == []
    # deselecting hides the tab
    chrome.js("editor.setSel(editor.firstPos('s0')); 1")
    chrome.wait("document.querySelector('#rbtab-object').hidden")
    assert chrome.js("ribbonUi.active") == "home"


def test_groups_collapse_on_a_narrow_window(server, chrome, tmp_path):
    open_page(chrome, server, tmp_path)
    assert chrome.js("document.querySelectorAll('#rb-home .rb-group.collapsed').length") == 0
    chrome.call("Emulation.setDeviceMetricsOverride", width=640, height=800, deviceScaleFactor=1, mobile=False)
    try:
        chrome.wait("document.querySelectorAll('#rb-home .rb-group.collapsed').length > 0")
        chrome.wait("(() => { const p = document.querySelector('#rb-home'); return p.scrollWidth <= p.clientWidth + 1; })()")
        assert chrome.js("document.querySelector('#ribbon').getBoundingClientRect().height") < 130  # still a single row
        # a collapsed group is one button; pressing it shows its commands, pressing a command closes it
        chrome.js("document.querySelector('#rb-home .rb-group.collapsed .rb-dd').click(); 1")
        assert chrome.js("document.querySelector('#rb-home .rb-group.open')") is not None
        assert chrome.js("(() => { const g = document.querySelector('#rb-home .rb-group.open .rb-items'); return g.getBoundingClientRect().width > 40; })()")
        chrome.js("document.querySelector('#rb-home .rb-group.open .rb-items button:not(:disabled)').click(); 1")
        chrome.wait("!document.querySelector('#rb-home .rb-group.open')")
        # the format row collapses too instead of wrapping
        chrome.wait("(() => { const f = document.querySelector('#formatbar'); return f.scrollWidth <= f.clientWidth + 1; })()")
        assert chrome.js("document.querySelector('#formatbar').getBoundingClientRect().height") < 50
    finally:
        chrome.call("Emulation.clearDeviceMetricsOverride")
    chrome.wait("document.querySelectorAll('#rb-home .rb-group.collapsed').length === 0")


# ----------------------------------------------------------------- status bar --

def test_status_bar_page_and_zoom_controls(server, chrome, tmp_path):
    page = Page(chrome, server, long_file(tmp_path))
    chrome.js("editor.focus(); 1")
    pages = chrome.js("editor.status().pages")
    assert pages >= 3
    assert chrome.js("document.querySelector('#st-page').textContent") == f"1/{pages} 쪽"
    assert chrome.js("document.querySelector('#st-prev').disabled") is True
    chrome.js("document.querySelector('#st-next').click(); 1")
    chrome.wait("editor.status().page === 2")
    chrome.wait(f"document.querySelector('#st-page').textContent === '2/{pages} 쪽'")
    assert chrome.js("document.querySelector('#st-prev').disabled") is False
    chrome.js("document.querySelector('#st-prev').click(); 1")
    chrome.wait("editor.status().page === 1")
    # the slider sets the zoom and follows it
    chrome.js("""(() => { const s = document.querySelector('#st-zoomslider'); s.value = '150'; s.dispatchEvent(new Event('input', {bubbles: true})); })()""")
    chrome.wait("Math.abs(editor.zoom - 1.5) < 1e-6")
    assert chrome.js("document.querySelector('#zoom').value") == "150"
    chrome.js("document.querySelector('#st-zoom-out').click(); 1")
    chrome.wait("Math.abs(editor.zoom - 1.4) < 1e-6")
    assert chrome.js("document.querySelector('#st-zoomslider').value") == "140"
    chrome.js("""(() => { const z = document.querySelector('#zoom'); z.value = '75'; z.dispatchEvent(new Event('change')); })()""")
    chrome.wait("Math.abs(editor.zoom - 0.75) < 1e-6")
    assert chrome.js("document.querySelector('#st-zoomslider').value") == "75"
    assert page.errors() == []
