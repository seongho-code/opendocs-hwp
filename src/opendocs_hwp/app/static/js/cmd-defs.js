// The built-in commands (see commands.js for the fields). Commands with `el` are the buttons that already existed:
// a command with `run` is wired here (the ribbon builder attaches the click), a command without it is wired by the
// feature module that owns the element and the registry only describes it (label, shortcut, placement, state).
//
// To add a feature: add its command here (or call registry.define from its own setup function), then list the id in
// MENUS and in a ribbon group (cmd-layout.js). Nothing else needs the HTML.

import * as Lists from './lists.js';
import { ARRANGE } from './arrange.js';
import { defineNumberingCommands } from './numdlg.js';
import { openCharDialog, openParaDialog } from './dialogs.js';
import { openTabDialog } from './tabdlg.js';
import { openPrintDialog } from './print.js';
import { openPreview } from './preview.js';
import { openTemplateGallery, saveAsTemplate } from './templates.js';
import { copySelection, pasteClipboard } from './contextmenu.js';
import { gotoPageIndex } from './outline.js';
import { openShortcutsDialog } from './shortcuts.js';
import { openPrefsDialog, getPrefs, setPrefs } from './prefs.js';
import * as U from './units.js';
import * as M from './model.js';
import { clearWatermark } from './borders.js';
import { openWatermarkDialog, clearTextWatermark, anyWatermark } from './textwm.js';
import { defineMasterCommands } from './masterpage.js';
import { defineManuscriptCommands } from './manuscript.js';
import { defineNoteCommands } from './noteshape.js';
import { defineLineNumberCommands } from './linenumber.js';
import { defineMemoCommands } from './cmd-memo.js';
import { defineWindowCommands } from './cmd-window.js';
import { defineHelpCommands } from './cmd-help.js';
import { defineMergeCommands } from './merge.js';
import { defineDrawlibCommands } from './drawlib.js';
import { definePageOpsCommands } from './pageops.js';
import { defineLabelCommands } from './labels.js';
import { defineCompareCommands } from './compare.js';
import { definePrivacyCommands } from './privacy.js';
import { defineHistoryCommands } from './history.js';
import { defineScriptCommands } from './security.js';
import { defineStyleIoCommands } from './styleio.js';
import { defineFieldCommands } from './cmd-fields.js';
import { defineConvCommands } from './cmd-conv.js';
import { defineTableStyleCommands } from './table-style.js';
import { defineBlockToolCommands } from './blocktools.js';
import { defineMacroCommands } from './macro.js';
import { defineTextDirCommands } from './textdir.js';

// icons of the arrange commands (js/arrange.js)
const ARRANGE_ICONS = {
  left: '<path d="M3 3v14 M6 5h11v4H6z M6 11h7v4H6z"/>', center: '<path d="M10 3v2 M10 9v2 M10 15v2 M4 5h12v4H4z M6 11h8v4H6z"/>',
  right: '<path d="M17 3v14 M3 5h11v4H3z M7 11h7v4H7z"/>', top: '<path d="M3 3h14 M5 6h4v11H5z M11 6h4v7h-4z"/>',
  middle: '<path d="M3 10h2 M9 10h2 M15 10h2 M5 4h4v12H5z M11 6h4v8h-4z"/>', bottom: '<path d="M3 17h14 M5 3h4v11H5z M11 7h4v7h-4z"/>',
  hspace: '<path d="M3 3v14 M17 3v14 M8 6h4v8H8z"/>', vspace: '<path d="M3 3h14 M3 17h14 M6 8h8v4H6z"/>',
  samew: '<path d="M4 4h12v4H4z M4 12h12v4H4z"/>', sameh: '<path d="M4 4h4v12H4z M12 4h4v12h-4z"/>', samesize: '<path d="M3 3h6v6H3z M11 11h6v6h-6z"/>',
};
const hasObject = ctx => !!(ctx.editor.selectedPicture?.() || ctx.editor.selectedObject?.());
const objectOf = ctx => ctx.editor.selectedPicture?.() || ctx.editor.selectedObject?.();
const para = (ctx, key) => ctx.st?.paraShape?.[key];
const heading = ctx => ctx.st?.paraShape?.heading || { type: 'NONE', level: 0 };

export function defineBuiltins(registry, app) {
  const { toast } = app;
  defineMasterCommands(registry, app);
  defineTextDirCommands(registry);
  defineManuscriptCommands(registry, app);
  defineNoteCommands(registry, app);
  defineLineNumberCommands(registry, app);
  defineMergeCommands(registry, app);
  defineDrawlibCommands(registry, app);
  definePageOpsCommands(registry, app);
  defineLabelCommands(registry, app);
  defineCompareCommands(registry, app);
  definePrivacyCommands(registry, app);
  defineHistoryCommands(registry, app);
  defineStyleIoCommands(registry, app);
  defineTableStyleCommands(registry, app);
  defineBlockToolCommands(registry, app); // 문단 정렬, 블록 계산
  defineMacroCommands(registry, app); // 매크로 (js/macro.js)
  defineScriptCommands(registry); // 문서 스크립트 (js/security.js)
  const notice = r => { if (r !== true && r) toast(r, 'error'); };
  const inTable = ctx => ctx.ts.inTable;
  const block = ctx => !!ctx.ts.block;
  const toggle = key => ({
    run: ({ editor }) => editor.toggleChar(key),
    checked: ctx => {
      const cs = ctx.st?.charShape;
      if (!cs) return false;
      return key === 'underline' ? !!cs.underline && cs.underline !== 'NONE' : !!cs[key];
    },
  });
  const align = (id, el, label, value, shortcut) => ({
    id, el, label, shortcut,
    run: ({ editor }) => editor.setPara({ align: value }),
    checked: ctx => para(ctx, 'align') === value,
  });

  registry.define([
    // ------------------------------------------------------------------ file
    { id: 'file.new', el: 'btn-new', label: '새 문서', menuLabel: '빈 문서', tip: '새 문서', run: () => app.newDoc(), keepFocus: true },
    { id: 'file.templates', label: '문서마당', menuLabel: '문서마당…', noRibbon: true, keepFocus: true,
      tip: '문서마당: 공문, 보고서, 이력서 같은 틀로 새 문서 만들기', run: () => openTemplateGallery(app) },
    { id: 'file.templateSave', label: '문서마당에 저장', menuLabel: '현재 문서를 문서마당에 저장…', noRibbon: true, keepFocus: true,
      tip: '지금 문서를 내 문서마당의 틀로 저장', run: () => saveAsTemplate(app) },
    { id: 'file.preview', label: '미리 보기', menuLabel: '미리 보기', noRibbon: true, keepFocus: true, shortcut: 'Mod+Alt+P',
      tip: '인쇄될 모양으로 쪽을 훑어봅니다 (Esc로 닫기)',
      run: ({ editor }) => (editor.noPrint ? toast('이 배포용 문서는 인쇄할 수 없습니다.', 'error') : openPreview(editor, { toast })) },
    { id: 'file.open', el: 'btn-open', label: '열기', menuLabel: '열기…', shortcut: 'Mod+O', run: () => app.openDialog('open'), keepFocus: true },
    { id: 'file.save', el: 'btn-save', label: '저장', menuLabel: '저장하기', shortcut: 'Mod+S', run: () => app.save(), keepFocus: true },
    { id: 'file.saveas', el: 'btn-saveas', label: '다른 이름으로', menuLabel: '다른 이름으로 저장하기…', tip: '다른 이름으로 저장', shortcut: 'Mod+Shift+S', run: () => app.saveAs(), keepFocus: true },
    { id: 'file.print', el: 'btn-print', label: '인쇄', menuLabel: '인쇄…', shortcut: 'Mod+P', run: ({ editor }) => (editor.noPrint ? toast('이 배포용 문서는 인쇄할 수 없습니다.', 'error') : openPrintDialog(editor)), keepFocus: true },
    { id: 'file.pdf', label: 'PDF로 저장', menuLabel: 'PDF로 저장…', noRibbon: true, keepFocus: true,
      tip: '인쇄할 모양 그대로 PDF 파일로 저장 (인쇄 창 없이)', run: () => app.savePdf() },
    { id: 'file.docinfo', el: 'vw-docinfo', label: '문서 정보', menuLabel: '문서 정보…', tip: '문서 정보: 제목, 지은이 등과 글자 수 같은 통계' },
    { id: 'file.recover', label: '자동 저장본 불러오기', menuLabel: '자동 저장본 불러오기…', icon: '<path d="M3 10a7 7 0 112 5 M3 16v-4h4 M10 6v4l3 2"/>', noRibbon: true,
      run: async () => { if (!(await app.autosave().check())) toast('복구할 자동 저장본이 없습니다.'); }, keepFocus: true },

    // ------------------------------------------------------------------ edit
    { id: 'edit.undo', el: 'btn-undo', label: '되돌리기', shortcut: 'Mod+Z', run: ({ editor }) => editor.undo(), enabled: ctx => ctx.editor.undoStack.length > 0 },
    { id: 'edit.redo', el: 'btn-redo', label: '다시 실행', shortcut: 'Mod+Shift+Z', run: ({ editor }) => editor.redo(), enabled: ctx => ctx.editor.redoStack.length > 0 },
    { id: 'edit.cut', label: '오려 두기', menuLabel: '잘라내기', shortcut: 'Mod+X', icon: '<circle cx="6" cy="15" r="2.2"/><circle cx="14" cy="15" r="2.2"/><path d="M7 13L14 3 M13 13L6 3"/>',
      run: ({ editor }) => copySelection(editor, true), enabled: ctx => !M.collapsed(ctx.editor.sel) },
    { id: 'edit.copy', label: '복사하기', shortcut: 'Mod+C', icon: '<path d="M7 7h9v10H7z M4 13V3h9"/>',
      run: ({ editor }) => copySelection(editor, false), enabled: ctx => !M.collapsed(ctx.editor.sel) },
    { id: 'edit.paste', label: '붙이기', shortcut: 'Mod+V', icon: '<path d="M6 4h8v2H6z M5 5H4v12h12V5h-1 M8 10h5 M8 13h5"/>',
      run: ({ editor }) => pasteClipboard(editor) },
    { id: 'edit.selectall', label: '모두 선택', shortcut: 'Mod+A', icon: '<path d="M3 3h14v14H3z M6 7h8 M6 10h8 M6 13h5" stroke-dasharray="2 2"/>',
      run: ({ editor }) => editor.selectAll() },
    { id: 'edit.find', el: 'btn-find', label: '찾기', menuLabel: '찾기…', shortcut: 'Mod+F', run: ({ app: a }) => a.finder.open(), keepFocus: true },
    { id: 'edit.replace', el: 'btn-replace', label: '바꾸기', menuLabel: '찾아 바꾸기…', shortcut: 'Mod+H', run: ({ app: a }) => a.finder.open({ replace: true }), keepFocus: true },
    { id: 'edit.findnext', label: '다음 찾기', noRibbon: true, menuLabel: '다음 찾기', shortcut: 'F3', tip: '다음 찾기 (찾기 창의 방향을 따릅니다)', icon: '<path d="M10 4v12 M5 11l5 5 5-5"/>', run: ({ app: a }) => a.finder.stepKey(1), keepFocus: true },
    { id: 'edit.findprev', label: '이전 찾기', noRibbon: true, menuLabel: '이전 찾기', shortcut: 'Shift+F3', tip: '이전 찾기', icon: '<path d="M10 16V4 M5 9l5-5 5 5"/>', run: ({ app: a }) => a.finder.stepKey(-1), keepFocus: true },
    { id: 'edit.goto', el: 'vw-goto', label: '찾아가기', menuLabel: '찾아가기…', tip: '찾아가기: 쪽, 줄, 책갈피', shortcut: 'Alt+G' },

    // ------------------------------------------------------------------ view
    { id: 'view.pane', el: 'vw-pane', label: '개요 보기', tip: '개요 보기 / 쪽 목록 창' },
    { id: 'view.pageoutline', el: 'vw-pageoutline', label: '쪽 윤곽', tip: '쪽 윤곽: 쪽의 여백과 쪽 사이를 보이거나 감춥니다' },
    { id: 'view.reading', el: 'vw-reading', label: '전체 화면', tip: '전체 화면 읽기 (Esc로 끝냄)' },
    { id: 'view.ruler', el: 'fmt-ruler', label: '눈금자', menuLabel: '눈금자', tip: '눈금자 보이기/감추기',
      run: ({ app: a }) => { app.rulerOn = !app.rulerOn; a.ruler().show(app.rulerOn); },
      checked: () => !!app.rulerOn },
    { id: 'view.marks', el: 'in-marks', label: '조판 부호', tip: '조판 부호 (책갈피·숨은 설명·하이퍼링크·누름틀 표시)' },
    // 보기 options of the screen only (never printed or saved); the settings keep them (js/prefs.js)
    { id: 'view.parabreaks', label: '문단 부호', noRibbon: true, tip: '문단 부호: 문단 끝에 ¶, 줄 바꿈에 ↵를 화면에만 보입니다 (인쇄되지 않습니다)',
      icon: '<path d="M12 4v12 M9 4v12 M12 4H8a3 3 0 0 0 0 6h1"/>', run: () => setPrefs({ view: { paraMarks: !getPrefs().view.paraMarks } }), checked: () => getPrefs().view.paraMarks },
    { id: 'view.transparent', label: '투명 선', noRibbon: true, tip: '투명 선: 선이 없는 표 칸의 테두리를 화면에만 점선으로 보입니다',
      icon: '<path d="M4 4h12v12H4z" stroke-dasharray="2 2"/>', run: () => setPrefs({ view: { transparent: !getPrefs().view.transparent } }), checked: () => getPrefs().view.transparent },
    { id: 'view.grid', label: '격자', noRibbon: true, tip: '격자: 개체를 맞추는 격자를 화면에만 보입니다',
      icon: '<path d="M4 4h12v12H4z M4 8h12 M4 12h12 M8 4v12 M12 4v12"/>', run: () => setPrefs({ view: { grid: !getPrefs().view.grid } }), checked: () => getPrefs().view.grid },
    { id: 'view.gridsnap', label: '격자에 맞춤', noRibbon: true, tip: '격자에 맞춤: 격자를 보일 때 개체를 옮기거나 크기를 바꾸면 격자 선에 맞춥니다',
      icon: '<path d="M4 4h12v12H4z M10 4v12 M4 10h12"/>', run: () => setPrefs({ view: { snap: !getPrefs().view.snap } }), checked: () => getPrefs().view.snap },
    { id: 'view.gridsize', label: '격자 간격', noRibbon: true, menuLabel: '격자 간격…', tip: '격자 간격 정하기', keepFocus: true,
      run: ({ editor }) => openGridDialog(editor) },
    ...[['100', '100%', 'M5 5h10v10H5z'], ['page', '쪽 맞춤', 'M6 3h8v14H6z'], ['fit', '폭 맞춤', 'M3 6h14v8H3z M6 10h8'], ['two', '두 쪽', 'M3 5h6v10H3z M11 5h6v10h-6z'], ['multi', '여러 쪽', 'M3 3h5v6H3z M12 3h5v6h-5z M3 11h5v6H3z M12 11h5v6h-5z']]
      .map(([mode, label, d]) => ({
        id: `view.zoom.${mode}`, label, menuLabel: mode === '100' ? '100%' : label, icon: `<path d="${d}"/>`,
        run: ({ editor }) => editor.viewUi.setMode(mode),
        checked: () => document.getElementById('zoom')?.value === mode,
      })),
    ...['50', '75', '125', '150', '200'].map(pct => ({
      id: `view.zoom.${pct}`, label: `${pct}%`, noRibbon: true,
      run: ({ editor }) => editor.viewUi.setMode(pct),
      checked: () => document.getElementById('zoom')?.value === pct,
    })),

    // ---------------------------------------------------------------- insert
    { id: 'insert.table', el: 'tb-insert', label: '표 만들기', menuLabel: '표 만들기…', run: () => app.tableDialog('insert'), keepFocus: true },
    { id: 'insert.picture', el: 'tb-picture', label: '그림', menuLabel: '그림 넣기…', tip: '그림 넣기 (PNG, JPEG, GIF, BMP; 붙여넣기·끌어놓기도 됩니다)' },
    { id: 'insert.equation', el: 'tb-equation', label: '수식', menuLabel: '수식 넣기…', tip: '수식 넣기', shortcut: 'Ctrl+N, M' },
    { id: 'insert.chart', el: 'tb-chart', label: '차트', menuLabel: '차트 넣기…', tip: '차트 넣기 / 선택한 차트의 데이터 편집' },
    { id: 'insert.video', label: '동영상', menuLabel: '동영상 넣기…', noRibbon: true,
      tip: '동영상 넣기: mp4, webm, mov, avi, wmv 파일 또는 웹 동영상 주소 (파일은 그림과 같이 20 MB까지). 고른 동영상은 Enter나 두 번 누르기로 재생합니다.',
      icon: '<path d="M3 5h14v10H3z M8 7.5v5l4.5-2.5z"/>', keepFocus: true, run: ({ editor }) => editor.openVideoDialog() },
    { id: 'insert.ole', label: 'OLE 개체', menuLabel: 'OLE 개체…', noRibbon: true,
      tip: 'OLE 개체 넣기: 엑셀·워드·파워포인트 문서나 다른 파일을 문서 안에 담습니다 (20 MB까지).',
      icon: '<path d="M4 3h8l4 4v10H4z M12 3v4h4 M7 11h6 M7 14h6"/>', keepFocus: true, run: ({ editor }) => editor.openObjectFileDialog(), enabled: ({ editor }) => !editor.readOnly },
    { id: 'ole.save', label: '포함된 파일 저장', menuLabel: '포함된 파일 저장', noRibbon: true, tip: '선택한 OLE 개체에 담긴 파일을 저장합니다',
      icon: '<path d="M10 3v9 M6 9l4 4 4-4 M4 16h12"/>', run: ({ editor }) => editor.saveEmbeddedFile(),
      enabled: ({ editor }) => !!editor.selectedEmbedded?.() },
    { id: 'ole.replace', label: '개체 파일 바꾸기', menuLabel: '개체 파일 바꾸기…', noRibbon: true, tip: '선택한 OLE 개체의 파일과 그림을 바꿉니다',
      icon: '<path d="M4 7h11 M12 4l3 3-3 3 M16 13H5 M8 10l-3 3 3 3"/>', run: ({ editor }) => editor.openReplaceObjectDialog(),
      enabled: ({ editor }) => !!editor.selectedEmbedded?.() && !editor.readOnly },
    { id: 'chart.data', label: '차트 데이터', menuLabel: '차트 데이터 편집…', tip: '선택한 차트의 종류·제목·데이터 편집', icon: '<path d="M3 17h14 M5 17V10h3v7 M9 17V5h3v12 M13 17V8h3v9"/>',
      run: ({ editor }) => editor.openChartDialog(), enabled: ({ editor }) => !!editor.selectedChart?.() },
    { id: 'chart.format', label: '차트 모양', menuLabel: '차트 모양…', tip: '선택한 차트의 영역·제목·범례·축·계열·색 구성표', icon: '<path d="M3 17h14 M3 3v14 M6 13l3-4 3 2 4-6"/>',
      run: ({ editor }) => editor.openChartFormat(), enabled: ({ editor }) => !!editor.selectedChart?.() },
    { id: 'chart.refresh', label: '표에서 새로 고침', menuLabel: '차트를 표에서 새로 고침', tip: '표와 연결된 차트의 데이터를 표에서 다시 읽습니다', icon: '<path d="M15 6a6 6 0 1 0 1 6 M15 2v4h-4"/>',
      run: ({ editor }) => editor.refreshChart(), enabled: ({ editor }) => !!editor.selectedChart?.()?.item.chart.link },
    { id: 'chart.unlink', label: '표와 연결 끊기', menuLabel: '차트의 표 연결 끊기', tip: '차트의 데이터는 두고 표와의 연결만 끊습니다', icon: '<path d="M8 12l-3 3a3 3 0 0 1-4-4l3-3 M12 8l3-3a3 3 0 0 1 4 4l-3 3 M4 4l12 12"/>',
      run: ({ editor }) => editor.unlinkChart(), enabled: ({ editor }) => !!editor.selectedChart?.()?.item.chart.link },
    { id: 'chart.swap', label: '행/열 바꾸기', menuLabel: '차트 행/열 바꾸기', tip: '선택한 차트의 계열과 항목을 서로 바꿉니다', icon: '<path d="M4 7h12 M13 4l3 3-3 3 M16 13H4 M7 10l-3 3 3 3"/>',
      run: ({ editor }) => editor.swapChartData(), enabled: ({ editor }) => !!editor.selectedChart?.() },
    ...[['check', '선택 상자', 'M4 4h12v12H4z M7 10l2 3 4-6'], ['radio', '라디오 단추', 'M10 3a7 7 0 1 0 0 14a7 7 0 0 0 0-14z M10 7a3 3 0 1 0 0 6a3 3 0 0 0 0-6z'],
      ['button', '명령 단추', 'M3 6h14v8H3z M6 10h8'], ['edit', '입력 상자', 'M3 6h14v8H3z M6 8v4'],
      ['combo', '콤보 상자', 'M3 6h14v8H3z M12 6v8 M13.5 9h3l-1.5 2z'], ['list', '목록 상자', 'M4 3h12v14H4z M6 7h8 M6 10h8 M6 13h8'],
      ['scroll', '스크롤 막대', 'M3 7h14v6H3z M3 7v6 M8 7v6 M12 7v6']]
      .map(([kind, label, d]) => ({
        id: `insert.form.${kind}`, label, menuLabel: `${label} 넣기`, tip: `${label} 넣기 (양식 개체)`, noRibbon: true, icon: `<path d="${d}"/>`,
        run: ({ editor }) => editor.insertForm(kind),
      })),
    { id: 'insert.line', el: 'sb-line', label: '선', tip: '선 (끌어서 그리기)' },
    { id: 'insert.rect', el: 'sb-rect', label: '사각형', tip: '사각형 (끌어서 그리기)' },
    { id: 'insert.ellipse', el: 'sb-ellipse', label: '타원', tip: '타원 (끌어서 그리기)' },
    { id: 'insert.textbox', el: 'sb-textbox', label: '글상자', tip: '글상자 (끌어서 그린 뒤 안에 글 입력)' },
    { id: 'insert.arc', el: 'sb-arc', label: '호', tip: '호 (끌어서 상자를 그린 뒤 호·부채꼴·활 고르기)' },
    { id: 'insert.polygon', el: 'sb-polygon', label: '다각형', tip: '다각형 (점을 누르고, 두 번 누르거나 Enter로 끝, Esc로 취소)' },
    { id: 'insert.curve', el: 'sb-curve', label: '곡선', tip: '곡선 (점을 누르고, 두 번 누르거나 Enter로 끝. Shift+누르기는 직선 구간)' },
    { id: 'insert.textart', el: 'sb-textart', label: '글맵시', tip: '글맵시 (끌어서 상자를 그린 뒤 글·글꼴·모양 고르기)' },
    { id: 'insert.connect', el: 'sb-connect', label: '연결선', tip: '연결선 (한 개체의 연결점에서 다른 개체의 연결점까지 끌기)' },
    { id: 'insert.link', el: 'in-link', label: '하이퍼링크', menuLabel: '하이퍼링크…', shortcut: 'Ctrl+K, H' },
    { id: 'insert.bookmark', el: 'in-bookmark', label: '책갈피', menuLabel: '책갈피…', shortcut: 'Ctrl+K, B' },
    { id: 'insert.click', el: 'in-click', label: '누름틀', menuLabel: '누름틀 만들기/고치기…', tip: '누름틀 만들기/고치기', shortcut: 'Ctrl+K, E' },
    { id: 'insert.comment', el: 'in-comment', label: '숨은 설명', menuLabel: '숨은 설명…', shortcut: 'Ctrl+N, H' },
    { id: 'insert.charmap', el: 'in-charmap', label: '문자표', menuLabel: '문자표…', shortcut: 'Ctrl+F10' },
    { id: 'insert.date', el: 'in-date', label: '날짜/시간', menuLabel: '날짜/시간 넣기…', tip: '날짜/시간 넣기', shortcut: 'Ctrl+K, D' },
    { id: 'insert.footnote', el: 'fb-footnote', label: '각주', shortcut: 'Ctrl+N, N' },
    { id: 'insert.endnote', el: 'fb-endnote', label: '미주', shortcut: 'Ctrl+N, E' },
    { id: 'insert.toc', el: 'vw-toc', label: '차례 만들기', menuLabel: '차례 만들기…', tip: '차례 만들기: 개요 수준이나 캡션으로 차례를 만들어 캐럿 자리에 넣습니다' },
    { id: 'insert.tocrefresh', el: 'vw-toc-refresh', label: '차례 새로 고침', tip: '차례 새로 고침: 제목과 쪽 번호를 다시 맞춥니다' },

    // ---------------------------------------------------------------- format
    { id: 'format.style', el: 'fmt-styledlg', label: '스타일', menuLabel: '스타일…', shortcut: 'F6' },
    { id: 'format.char', el: 'fmt-chardlg', label: '글자 모양', menuLabel: '글자 모양…', shortcut: 'Alt+L', run: ({ editor }) => openCharDialog(editor), keepFocus: true },
    { id: 'format.para', el: 'fmt-paradlg', label: '문단 모양', menuLabel: '문단 모양…', shortcut: 'Alt+T', run: ({ editor }) => openParaDialog(editor), keepFocus: true },
    { id: 'format.tabs', el: 'fmt-tabdlg', label: '탭 설정', menuLabel: '탭 설정…', tip: '탭 설정 (탭 위치·종류·채움)', run: ({ editor }) => openTabDialog(editor, { def: editor.currentTabs() }), keepFocus: true },
    { id: 'format.bold', el: 'fmt-bold', label: '진하게', shortcut: 'Mod+B', ...toggle('bold') },
    { id: 'format.italic', el: 'fmt-italic', label: '기울임', shortcut: 'Mod+I', ...toggle('italic') },
    { id: 'format.underline', el: 'fmt-underline', label: '밑줄', shortcut: 'Mod+U', ...toggle('underline') },
    { id: 'format.strike', el: 'fmt-strike', label: '취소선', ...toggle('strike') },
    { id: 'format.sup', el: 'fmt-sup', label: '위 첨자', ...toggle('sup') },
    { id: 'format.sub', el: 'fmt-sub', label: '아래 첨자', ...toggle('sub') },
    { id: 'format.bigger', el: 'fmt-bigger', label: '글자 크게', shortcut: 'Mod+]', run: ({ editor }) => editor.stepSize(1) },
    { id: 'format.smaller', el: 'fmt-smaller', label: '글자 작게', shortcut: 'Mod+[', run: ({ editor }) => editor.stepSize(-1) },
    { id: 'format.noshade', el: 'fmt-noshade', label: '형광펜 지우기', run: ({ editor }) => editor.setChar({ shade: null }) },
    align('format.justify', 'fmt-justify', '양쪽 정렬', 'JUSTIFY', 'Mod+Shift+M'),
    align('format.left', 'fmt-left', '왼쪽 정렬', 'LEFT', 'Mod+Shift+L'),
    align('format.center', 'fmt-center', '가운데 정렬', 'CENTER', 'Mod+Shift+C'),
    align('format.right', 'fmt-right', '오른쪽 정렬', 'RIGHT', 'Mod+Shift+R'),
    align('format.distribute', 'fmt-distribute', '배분 정렬', 'DISTRIBUTE', 'Mod+Shift+T'),
    { id: 'format.bullet', el: 'fmt-bullet', label: '글머리표', run: ({ editor }) => Lists.toggleBullet(editor), checked: ctx => heading(ctx).type === 'BULLET' },
    { id: 'format.bulletmenu', el: 'fmt-bullet-menu', label: '글머리표 모양', noMenu: true, cls: 'narrow' },
    { id: 'format.number', el: 'fmt-number', label: '문단 번호', run: ({ editor }) => Lists.toggleNumber(editor), checked: ctx => heading(ctx).type === 'NUMBER' },
    { id: 'format.numbermenu', el: 'fmt-number-menu', label: '문단 번호 모양', noMenu: true, cls: 'narrow' },
    { id: 'format.leveldown', el: 'fmt-level-down', label: '한 수준 감소', menuLabel: '수준 감소', shortcut: 'Mod+NumPad−', run: ({ editor }) => Lists.shiftLevel(editor, -1),
      enabled: ctx => heading(ctx).type !== 'NONE' && heading(ctx).level > 0 },
    { id: 'format.levelup', el: 'fmt-level-up', label: '한 수준 증가', menuLabel: '수준 증가', shortcut: 'Mod+NumPad＋', run: ({ editor }) => Lists.shiftLevel(editor, 1),
      enabled: ctx => heading(ctx).type !== 'NONE' && heading(ctx).level < Lists.maxLevel(ctx.editor.doc, heading(ctx), ctx.editor.sel.focus.list) },
    { id: 'format.object', el: 'sb-props', label: '개체 속성', menuLabel: '개체 속성…', tip: '개체 속성 (그림·도형을 두 번 누르거나 Alt+Enter)', shortcut: 'Alt+Enter' },
    { id: 'format.select', el: 'sb-select', label: '개체 선택', tip: '개체 선택 (끌어서 상자 안의 개체를 모두 고르기. Shift+누르기로도 여러 개 선택)' },
    { id: 'format.group', el: 'sb-group', label: '묶기', menuLabel: '개체 묶기', shortcut: 'G' },
    { id: 'format.ungroup', el: 'sb-ungroup', label: '풀기', menuLabel: '개체 풀기', shortcut: 'U' },
    ...ARRANGE.map(([how, label]) => ({ id: `format.arrange.${how}`, label, menuLabel: label, icon: ARRANGE_ICONS[how],
      run: c => c.editor.arrangeObjects(how), enabled: ctx => !!ctx.editor.arrangeState?.() })),
    { id: 'format.textbox.link', label: '글상자 연결', menuLabel: '글상자 연결', tip: '선택한 글상자의 넘치는 글이 다음 빈 글상자로 이어지게 합니다',
      icon: '<path d="M2 3h7v7H2z M11 10h7v7h-7z M9 6h5v4 M12 8l2 2 2-2"/>', keepFocus: true,
      run: c => c.editor.startLink(), enabled: ctx => !ctx.editor.readOnly && !!ctx.editor.linkState?.()?.canLink },
    { id: 'format.textbox.unlink', label: '연결 끊기', menuLabel: '글상자 연결 끊기', tip: '글상자 연결을 끊습니다. 글은 앞 글상자에 남습니다',
      icon: '<path d="M2 3h7v7H2z M11 10h7v7h-7z M12 5l5 5 M17 5l-5 5"/>', keepFocus: true,
      run: c => c.editor.unlinkBox(), enabled: ctx => !ctx.editor.readOnly && !!ctx.editor.linkState?.()?.canUnlink },
    { id: 'format.front', label: '맨 앞으로', menuLabel: '맨 앞으로', icon: '<path d="M3 7h9v9H3z M8 3h9v9H8z"/>', run: c => c.editor.moveZ(objectOf(c).item.c, 'front'), enabled: ctx => hasObject(ctx) && !!ctx.editor.moveZ },
    { id: 'format.forward', label: '앞으로', menuLabel: '앞으로', icon: '<path d="M3 8h8v8H3z M9 4h8v8H9z"/>', run: c => c.editor.moveZ(objectOf(c).item.c, 'forward'), enabled: ctx => hasObject(ctx) && !!ctx.editor.moveZ },
    { id: 'format.backward', label: '뒤로', menuLabel: '뒤로', icon: '<path d="M9 4h8v8H9z M3 8h8v8H3z"/>', run: c => c.editor.moveZ(objectOf(c).item.c, 'backward'), enabled: ctx => hasObject(ctx) && !!ctx.editor.moveZ },
    { id: 'format.back', label: '맨 뒤로', menuLabel: '맨 뒤로', icon: '<path d="M8 3h9v9H8z M3 7h9v9H3z"/>', run: c => c.editor.moveZ(objectOf(c).item.c, 'back'), enabled: ctx => hasObject(ctx) && !!ctx.editor.moveZ },
    { id: 'format.rot90', label: '오른쪽으로 90도', menuLabel: '오른쪽으로 90도 돌리기', icon: '<path d="M15 10a5 5 0 11-2-4 M15 3v4h-4"/>',
      run: c => { const o = objectOf(c); c.editor.rotateObject(o.item.c, { angle: ((o.item.angle || 0) + 90) % 360 }); }, enabled: ctx => hasObject(ctx) && !!ctx.editor.rotateObject },
    { id: 'format.fliph', label: '좌우 대칭', icon: '<path d="M10 3v14 M7 6L3 15h4z M13 6l4 9h-4z"/>', run: c => c.editor.flipObject(objectOf(c).item.c, 'h'), enabled: ctx => hasObject(ctx) && !!ctx.editor.flipObject },
    { id: 'format.flipv', label: '상하 대칭', icon: '<path d="M3 10h14 M6 7l9-4v4z M6 13l9 4v-4z"/>', run: c => c.editor.flipObject(objectOf(c).item.c, 'v'), enabled: ctx => hasObject(ctx) && !!ctx.editor.flipObject },

    // ------------------------------------------------------------------ page
    { id: 'page.setup', el: 'pg-setup', label: '편집 용지', menuLabel: '편집 용지…', shortcut: 'F7' },
    { id: 'page.border', el: 'pg-border', label: '쪽 테두리', menuLabel: '쪽 테두리/배경…', tip: '쪽 테두리/배경' },
    { id: 'page.watermark', label: '워터마크', menuLabel: '워터마크 넣기…', noRibbon: true, keepFocus: true,
      tip: '워터마크 넣기: 그림(쪽 배경 그림 + 워터마크 효과) 또는 글자(바탕쪽의 글상자·글맵시)', run: ({ editor }) => openWatermarkDialog(editor, { toast }) },
    { id: 'page.watermarkDel', label: '워터마크 지우기', menuLabel: '워터마크 지우기', noRibbon: true, tip: '워터마크 지우기: 쪽 배경 그림과 글자 워터마크',
      run: ({ editor }) => { clearTextWatermark(editor); clearWatermark(editor); }, enabled: ctx => anyWatermark(ctx.editor) },
    { id: 'page.break', el: 'btn-pagebreak', label: '쪽 나누기', shortcut: 'Mod+Enter', run: ({ editor }) => editor.splitParagraph({ pageBreak: true }) },
    { id: 'page.section', el: 'pg-section', label: '구역 나누기', shortcut: 'Alt+Shift+Enter' },
    { id: 'page.columns', el: 'pg-columns', label: '다단 설정', menuLabel: '다단 설정…', tip: '다단 설정 (단 개수·종류·너비·구분선)' },
    { id: 'page.colbreak', el: 'pg-colbreak', label: '단 나누기', shortcut: 'Ctrl+Shift+Enter' },
    { id: 'page.colsplit', el: 'pg-colsplit', label: '다단 나누기', tip: '다단 나누기: 여기부터 새 다단', shortcut: 'Ctrl+Alt+Enter' },
    { id: 'page.newnum', el: 'pg-newnum', label: '새 번호로', menuLabel: '새 번호로 시작…', tip: '새 번호로 시작' },
    { id: 'page.hide', el: 'pg-hide', label: '감추기', menuLabel: '감추기…', tip: '감추기 (머리말·꼬리말·쪽 번호·테두리·배경)' },
    { id: 'page.header', el: 'fb-header', label: '머리말', menuLabel: '머리말 넣기/고치기…', tip: '머리말 넣기/고치기 (쪽 → 머리말/꼬리말)' },
    { id: 'page.footer', el: 'fb-footer', label: '꼬리말', menuLabel: '꼬리말 넣기/고치기…', tip: '꼬리말 넣기/고치기' },
    { id: 'page.furnitureDel', el: 'fb-remove', label: '머리말/꼬리말 지우기', tip: '커서가 있는 머리말/꼬리말 지우기' },
    { id: 'page.number', el: 'fb-pagenum', label: '쪽 번호', menuLabel: '쪽 번호 매기기…', tip: '쪽 번호 매기기' },

    // ----------------------------------------------------------------- table
    { id: 'table.rowAbove', el: 'tb-row-above', label: '위 줄 추가', menuLabel: '위쪽에 줄 추가', tip: '위에 줄 추가', run: ({ editor }) => editor.addRow(false), enabled: inTable },
    { id: 'table.rowBelow', el: 'tb-row-below', label: '아래 줄 추가', menuLabel: '아래쪽에 줄 추가', tip: '아래에 줄 추가', shortcut: 'Ctrl+Enter', run: ({ editor }) => editor.addRow(true), enabled: inTable },
    { id: 'table.colLeft', el: 'tb-col-left', label: '왼쪽 칸 추가', menuLabel: '왼쪽에 칸 추가', tip: '왼쪽에 칸 추가', run: ({ editor }) => editor.addColumn(false), enabled: inTable },
    { id: 'table.colRight', el: 'tb-col-right', label: '오른쪽 칸 추가', menuLabel: '오른쪽에 칸 추가', tip: '오른쪽에 칸 추가', run: ({ editor }) => editor.addColumn(true), enabled: inTable },
    { id: 'table.delRow', el: 'tb-del-row', label: '줄 지우기', run: ({ editor }) => editor.removeRows(), enabled: inTable },
    { id: 'table.delCol', el: 'tb-del-col', label: '칸 지우기', run: ({ editor }) => editor.removeColumns(), enabled: inTable },
    { id: 'table.delTable', el: 'tb-del-table', label: '표 지우기', run: ({ editor }) => editor.removeTable(), enabled: inTable },
    { id: 'table.cellBlock', el: 'tb-cellblock', label: '셀 블록', menuLabel: '셀 블록 지정', tip: '셀 블록 지정', shortcut: 'F5', run: ({ editor }) => editor.cycleCellSel(), enabled: inTable, checked: ctx => !!ctx.ts.block },
    { id: 'table.merge', el: 'tb-merge', label: '셀 합치기', tip: '셀 합치기 (셀 블록에서 M)', run: ({ editor }) => editor.mergeCells(), enabled: ctx => !!ctx.ts.canMerge },
    { id: 'table.split', el: 'tb-split', label: '셀 나누기', menuLabel: '셀 나누기…', tip: '셀 나누기 (S)', run: () => app.tableDialog('split'), enabled: ctx => !!ctx.ts.canSplit, keepFocus: true },
    { id: 'table.noFill', el: 'tb-nofill', label: '셀 배경 지우기', run: ({ editor }) => editor.setCellFill(null), enabled: inTable },
    { id: 'table.borderOn', el: 'tb-border-on', label: '테두리', menuLabel: '셀 테두리 모두 그리기', tip: '셀 테두리 모두 그리기', run: ({ editor }) => editor.setCellBorders(true), enabled: inTable },
    { id: 'table.borderOff', el: 'tb-border-off', label: '테두리 없음', menuLabel: '셀 테두리 없애기', tip: '셀 테두리 없애기', run: ({ editor }) => editor.setCellBorders(false), enabled: inTable },
    { id: 'table.props', el: 'tb-props', label: '표/셀 속성', menuLabel: '표/셀 속성…', tip: '표/셀 속성 (셀 블록에서 P)', run: ({ editor }) => editor.openTableProps(), enabled: inTable },
    { id: 'table.equalW', el: 'tb-equal-w', label: '너비 같게', menuLabel: '셀 너비를 같게', tip: '셀 너비를 같게 (셀 블록에서 W)', run: ({ editor }) => editor.equalizeWidths(), enabled: block },
    { id: 'table.equalH', el: 'tb-equal-h', label: '높이 같게', menuLabel: '셀 높이를 같게', tip: '셀 높이를 같게 (셀 블록에서 H)', run: ({ editor }) => editor.equalizeHeights(), enabled: block },
    { id: 'table.grid', el: 'tb-grid', label: '줄/칸 수', menuLabel: '줄/칸 개수 정하기…', tip: '줄/칸 개수 정하기', run: ({ editor }) => editor.openGridDialog(), enabled: inTable },
    { id: 'table.splitTable', el: 'tb-split-table', label: '표 나누기', shortcut: 'Ctrl+N, A', run: ({ editor }) => notice(editor.splitTable()), enabled: inTable },
    { id: 'table.joinTable', el: 'tb-join-table', label: '표 붙이기', shortcut: 'Ctrl+N, Z', run: ({ editor }) => notice(editor.joinTable()), enabled: inTable },
    { id: 'table.sum', el: 'tb-sum', label: '합계', menuLabel: '블록 합계', tip: '블록 합계 (셀 블록에서)', shortcut: 'Mod+Shift+S', run: ({ editor }) => notice(editor.calcBlock('sum')), enabled: block },
    { id: 'table.avg', el: 'tb-avg', label: '평균', menuLabel: '블록 평균', tip: '블록 평균 (셀 블록에서)', shortcut: 'Mod+Shift+A', run: ({ editor }) => notice(editor.calcBlock('avg')), enabled: block },
    { id: 'table.prod', el: 'tb-prod', label: '곱', menuLabel: '블록 곱', tip: '블록 곱 (셀 블록에서)', shortcut: 'Mod+Shift+P', run: ({ editor }) => notice(editor.calcBlock('prod')), enabled: block },
    { id: 'table.sort', el: 'tb-sort', label: '정렬', menuLabel: '블록 정렬…', tip: '블록 정렬', run: ({ editor }) => editor.openSortDialog(), enabled: block },
    { id: 'table.toText', el: 'tb-to-text', label: '표→글', menuLabel: '표를 문자열로…', tip: '표를 문자열로', run: ({ editor }) => editor.openConvertDialog(false), enabled: inTable },
    { id: 'table.toTable', el: 'tb-to-table', label: '글→표', menuLabel: '문자열을 표로…', tip: '문자열을 표로 (글을 블록으로 지정한 뒤)', run: ({ editor }) => editor.openConvertDialog(true) },

    // ---------------------------------------------------------------- review
    { id: 'review.record', el: 'tr-record', label: '변경 내용 기록', shortcut: 'Ctrl+Shift+E' },
    { id: 'review.accept', el: 'tr-accept', label: '적용', menuLabel: '변경 내용 적용', tip: '변경 내용 적용 (캐럿 또는 선택한 곳의 변경)' },
    { id: 'review.reject', el: 'tr-reject', label: '취소', menuLabel: '변경 내용 취소', tip: '변경 내용 취소 (캐럿 또는 선택한 곳의 변경)' },
    { id: 'review.acceptAll', el: 'tr-accept-all', label: '모두 적용', menuLabel: '모든 변경 내용 적용', tip: '모든 변경 내용 적용' },
    { id: 'review.rejectAll', el: 'tr-reject-all', label: '모두 취소', menuLabel: '모든 변경 내용 취소', tip: '모든 변경 내용 취소' },
    { id: 'review.author', el: 'tr-author', label: '작성자…', menuLabel: '변경 내용 작성자…', tip: '변경 내용 작성자', glyph: '작성자…' },
    ...[['all', '최종본 및 변경 내용'], ['final', '최종본'], ['original', '원본']].map(([v, label]) => ({
      id: `review.view.${v}`, label, noRibbon: true,
      run: () => { const s = document.getElementById('tr-view'); s.value = v; s.dispatchEvent(new Event('change')); },
      checked: () => document.getElementById('tr-view')?.value === v,
    })),

    // ----------------------------------------------------------------- tools
    { id: 'tools.shortcuts', label: '단축키 목록', noRibbon: true, menuLabel: '단축키 목록…', icon: '<path d="M3 5h14v10H3z M6 8h1 M9 8h1 M12 8h1 M6 11h8"/>', run: () => openShortcutsDialog({ toast }), keepFocus: true },
    { id: 'tools.prefs', label: '환경 설정', noRibbon: true, menuLabel: '환경 설정…', tip: '환경 설정: 새 문서 글꼴, 자동 저장, 단위, 단축키가 아닌 이 브라우저의 설정', icon: '<path d="M4 6h12 M4 10h12 M4 14h12 M7 4v4 M12 8v4 M9 12v4"/>', run: () => openPrefsDialog({ editor: app.editor, toast, faces: () => app.faces?.() || [] }), keepFocus: true },
    { id: 'insert.file', noRibbon: true, label: '문서 끼워 넣기', menuLabel: '문서 끼워 넣기…', tip: '다른 문서(HWPX, HWP 5.0, HWP 3.0)의 내용을 캐럿 자리에 끼워 넣습니다', icon: '<path d="M5 3h7l3 3v11H5z M12 3v3h3 M8 11h4 M10 9v4"/>', run: () => app.insertFile(), enabled: ctx => !ctx.editor.readOnly, keepFocus: true },
    { id: 'security.password', noRibbon: true, label: '문서 암호 설정', menuLabel: '문서 암호 설정…', enabled: () => false, tip: '지원하지 않습니다', run: () => {} },
    { id: 'security.distribution', noRibbon: true, label: '배포용 문서로 저장', menuLabel: '배포용 문서로 저장…', enabled: ctx => !ctx.editor.readOnly, tip: '새 .hwp 파일로 배포용 문서(읽기 전용, 인쇄·복사 제한)를 만듭니다', run: () => app.distribution(), keepFocus: true },
  ]);

  defineNumberingCommands(registry, app);
  defineMemoCommands(registry, app); // 메모, 덧말, 글자 겹치기, 상용구
  defineWindowCommands(registry, app); // 문서 닫기, 창 메뉴, 창 나누기 (js/doctabs.js, split.js)
  defineHelpCommands(registry, app); // 도움말 > opendocs-hwp 정보 (고지, 라이선스, 상표)
  defineFieldCommands(registry, app); // 필드 입력, 상호 참조, 찾아보기, 계산식
  defineConvCommands(registry, app); // 모양 복사, 글자 바꾸기, 문단 첫 글자 장식, 골라 붙이기, 조판 부호 지우기, 빠른 교정

  // buttons whose module keeps aria-pressed itself
  for (const id of ['insert.line', 'insert.rect', 'insert.ellipse', 'insert.textbox', 'insert.arc', 'insert.polygon', 'insert.curve',
    'insert.textart', 'insert.connect', 'format.select', 'view.pane', 'view.marks', 'view.reading', 'view.pageoutline', 'review.record']) {
    registry.get(id).toggle = true;
  }
  registry.get('view.pageoutline').pressed = true;
}

// 보기 > 격자 간격…: the spacing of the drawing grid in the unit of 환경 설정.
function openGridDialog(editor) {
  document.getElementById('grid-dialog')?.remove();
  const dlg = document.createElement('dialog');
  dlg.id = 'grid-dialog';
  dlg.className = 'fmt-dialog';
  const form = document.createElement('form');
  form.method = 'dialog';
  const h2 = document.createElement('h2');
  h2.textContent = '격자 간격';
  const label = document.createElement('label');
  label.className = 'row';
  const span = document.createElement('span');
  span.className = 'lbl';
  span.textContent = U.tr('간격 (mm)');
  const input = document.createElement('input');
  input.id = 'grid-size';
  input.type = 'number';
  input.className = 'num';
  input.min = String(U.step());
  input.step = String(U.step());
  input.value = String(U.fromUnits(getPrefs().view.gridSize));
  label.append(span, input);
  const err = document.createElement('div');
  err.className = 'dlg-error';
  err.id = 'grid-error';
  const buttons = document.createElement('div');
  buttons.className = 'buttons';
  const cancel = document.createElement('button');
  cancel.type = 'button';
  cancel.id = 'grid-cancel';
  cancel.textContent = '취소';
  const ok = document.createElement('button');
  ok.type = 'submit';
  ok.id = 'grid-ok';
  ok.className = 'primary';
  ok.textContent = '설정';
  buttons.append(cancel, ok);
  form.append(h2, label, err, buttons);
  dlg.append(form);
  document.body.append(dlg);
  form.addEventListener('submit', e => {
    e.preventDefault();
    const units = U.toUnits(input.value);
    if (!(units >= 100 && units <= 28350)) { err.textContent = `간격은 ${U.fromMm(1.4)}에서 ${U.fromMm(100)} ${U.label()} 사이여야 합니다.`; return; }
    setPrefs({ view: { gridSize: units } });
    dlg.close();
  });
  cancel.addEventListener('click', () => dlg.close());
  let retired = false;
  const retire = () => { if (retired) return; retired = true; dlg.remove(); editor.focus(); };
  const close = dlg.close.bind(dlg);
  dlg.close = (...a) => { close(...a); retire(); };
  dlg.addEventListener('close', retire);
  dlg.showModal();
  input.focus();
}
