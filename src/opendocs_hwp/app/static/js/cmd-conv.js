// Commands of the editing conveniences (editconv.js, dropcap.js, autocorrect.js). All of them live in menus only
// (`noRibbon`); the placement is in cmd-layout.js. Called from defineBuiltins (cmd-defs.js).

import { loadConfig, toggleAutoCorrect } from './autocorrect.js';
import { loadConfig as spellConfig } from './spell.js';

export function defineConvCommands(registry, app) {
  const { toast } = app;
  registry.define([
    { id: 'format.copyshape', label: '모양 복사', menuLabel: '모양 복사', noRibbon: true, shortcut: 'Alt+C', keepFocus: true,
      tip: '모양 복사: 선택 없이 누르면 캐럿 자리의 글자·문단 모양을 복사하고, 글을 블록으로 잡고 누르면 적용한다',
      icon: '<path d="M4 4h8v4H4z M12 6h3v4H9v2 M9 12v4"/>', run: ({ editor }) => editor.convUi.copyShape() },
    { id: 'edit.hanja', label: '한자로 바꾸기', menuLabel: '한자로 바꾸기…', noRibbon: true, keepFocus: true, shortcut: 'F9',
      tip: '한자로 바꾸기: 고른 글이나 캐럿 앞 낱말의 한자를 골라 바꾼다 (한자 앞이면 한글로)', icon: '<path d="M4 5h12 M10 3v4 M6 9h8 M7 9c1 4 5 7 9 8 M13 9c-1 4-5 7-9 8"/>',
      run: ({ editor }) => editor.hanjaUi.toHanja() },
    { id: 'edit.hangul', label: '한글로 바꾸기', menuLabel: '한자를 한글로 바꾸기', noRibbon: true, keepFocus: true,
      tip: '한글로 바꾸기: 고른 글이나 캐럿 앞의 한자를 한글로 바꾼다', icon: '<path d="M4 6h6 M7 3v3 M7 9a2.5 2.5 0 1 0 0 5a2.5 2.5 0 1 0 0-5 M14 3v14 M14 10h3"/>',
      run: ({ editor }) => editor.hanjaUi.toHangul() },
    { id: 'format.changecase', label: '글자 바꾸기', menuLabel: '글자 바꾸기…', noRibbon: true, keepFocus: true,
      tip: '글자 바꾸기: 고른 글의 대/소문자, 전각/반각을 바꾼다', icon: '<path d="M3 15l4-10 4 10 M4.5 11h5 M13 8h4 M13 15h4 M15 8v7"/>',
      run: ({ editor }) => editor.convUi.changeCase() },
    { id: 'format.dropcap', label: '문단 첫 글자 장식', menuLabel: '문단 첫 글자 장식…', noRibbon: true, keepFocus: true,
      tip: '문단 첫 글자 장식: 문단의 첫 글자를 크게 만들어 본문이 둘레로 흐르게 한다', icon: '<path d="M3 4h6v6H3z M11 5h6 M11 9h6 M3 14h14"/>',
      run: ({ editor }) => editor.convUi.dropCap() },
    { id: 'edit.pastespecial', label: '골라 붙이기', menuLabel: '골라 붙이기…', noRibbon: true, shortcut: 'Ctrl+Alt+V', keepFocus: true,
      tip: '골라 붙이기: 원본 형식 유지 / 텍스트만 / 현재 모양에 맞춤', icon: '<path d="M6 4h8v3H6z M5 6H4v11h12V6h-1 M8 11h4 M8 14h4"/>',
      run: ({ editor }) => editor.convUi.pasteSpecial() },
    { id: 'edit.clearctrl', label: '조판 부호 지우기', menuLabel: '조판 부호 지우기…', noRibbon: true, keepFocus: true,
      tip: '조판 부호 지우기: 고른 범위에서 표·그림·필드 같은 조판 부호를 종류별로 지운다', icon: '<path d="M4 6h12 M4 10h12 M4 14h6 M12 12l4 4 M16 12l-4 4"/>',
      run: ({ editor }) => editor.convUi.clearControls() },
    { id: 'tools.spell', label: '맞춤법 검사', menuLabel: '맞춤법 검사…', noRibbon: true, keepFocus: true, shortcut: 'F8',
      tip: '맞춤법 검사: 문서를 처음부터 살피며 틀린 말을 고친다 (이 컴퓨터에서만 검사합니다)', icon: '<path d="M3 13l4-9 4 9 M4.5 10h5 M11 14l2 3 5-6"/>',
      run: ({ editor }) => editor.spell.open() },
    { id: 'tools.spell.toggle', label: '맞춤법 도우미', menuLabel: '맞춤법 도우미 (틀린 말에 밑줄)', noRibbon: true, keepFocus: true,
      tip: '맞춤법 도우미: 틀린 말에 빨간 밑줄을 긋는 것을 켜거나 끈다 (화면에만 보입니다)', icon: '<path d="M3 15q1.500-3 3 0t3 0t3 0t3 0 M6 5h8 M10 5v6"/>',
      run: ({ editor }) => { editor.spell.setOn(!editor.spell.on); toast(editor.spell.on ? '맞춤법 도우미를 켰습니다.' : '맞춤법 도우미를 껐습니다.'); },
      checked: () => spellConfig().on },
    { id: 'tools.spell.words', label: '맞춤법 사용자 사전', menuLabel: '맞춤법 사용자 사전…', noRibbon: true, keepFocus: true,
      tip: '맞춤법 사용자 사전: 맞다고 볼 낱말을 보고, 지우고, 가져오고 내보낸다', icon: '<path d="M5 3h10v14H5z M8 7h4 M8 10h4"/>',
      run: ({ editor }) => editor.spell.openWords() },
    { id: 'tools.autocorrect', label: '빠른 교정', menuLabel: '빠른 교정…', noRibbon: true, keepFocus: true,
      tip: '빠른 교정: 입력할 때 자동으로 고칠 글(예: (c)→©)의 표를 고친다', icon: '<path d="M4 5h5 M4 9h5 M4 13h5 M11 7l2 2 4-4 M11 14h6"/>',
      run: ({ editor }) => editor.convUi.autoCorrect() },
    { id: 'tools.autocorrect.toggle', label: '자동 고침', menuLabel: '입력할 때 자동 고침', noRibbon: true, keepFocus: true,
      tip: '입력할 때 자동 고침을 켜거나 끈다', icon: '<path d="M4 10l4 4 8-8"/>',
      run: () => toast(toggleAutoCorrect() ? '자동 고침을 켰습니다.' : '자동 고침을 껐습니다.'),
      checked: () => loadConfig().on },
  ]);
}
