// 창 menu and 보기 > 창 나누기: the commands of the document tabs (js/doctabs.js) and the split view (js/split.js).
// `app.tabs()` / `app.split()` are the controllers (app.js passes them to registry.init).

export function defineWindowCommands(registry, app) {
  const tabs = () => app.tabs();
  const split = () => app.split();
  const many = () => (tabs()?.tabs.length || 0) > 1;
  const icon = d => `<path d="${d}"/>`;

  registry.define([
    { id: 'file.close', label: '문서 닫기', menuLabel: '문서 닫기', shortcut: 'Alt+W', noRibbon: true, keepFocus: true,
      tip: '지금 문서의 탭을 닫습니다. 저장하지 않은 변경이 있으면 묻습니다 (브라우저가 Ctrl/⌘+W를 가로채므로 Alt+W)',
      icon: icon('M5 5l10 10 M15 5L5 15'), run: () => tabs().closeActive() },
    { id: 'window.list', label: '문서 목록', menuLabel: '문서 목록…', noRibbon: true, keepFocus: true,
      tip: '열려 있는 문서를 보고 바꿉니다', icon: icon('M4 5h12 M4 10h12 M4 15h12'), run: () => tabs().openList() },
    { id: 'window.next', label: '다음 문서', menuLabel: '다음 문서', shortcut: 'Ctrl+Tab', noRibbon: true, keepFocus: true,
      tip: '다음 문서 탭 (Ctrl+Tab, Alt+PageDown)', icon: icon('M7 4l6 6-6 6'), run: () => tabs().next(), enabled: many },
    { id: 'window.prev', label: '이전 문서', menuLabel: '이전 문서', shortcut: 'Ctrl+Shift+Tab', noRibbon: true, keepFocus: true,
      tip: '이전 문서 탭 (Ctrl+Shift+Tab, Alt+PageUp)', icon: icon('M13 4l-6 6 6 6'), run: () => tabs().prev(), enabled: many },
    { id: 'window.closeothers', label: '다른 문서 모두 닫기', menuLabel: '다른 문서 모두 닫기', noRibbon: true, keepFocus: true,
      tip: '지금 문서만 남기고 닫습니다 (저장하지 않은 문서는 묻습니다)', icon: icon('M5 5l10 10 M15 5L5 15'), run: () => tabs().closeOthers(), enabled: many },

    // 보기 > 창 나누기: 가로 = one pane above the other, 세로 = side by side
    { id: 'view.split.h', label: '가로 나누기', menuLabel: '가로 나누기', noRibbon: true, keepFocus: true,
      tip: '창 나누기: 같은 문서를 위아래 두 창으로 봅니다 (스크롤과 배율이 따로)', icon: icon('M3 4h14v12H3z M3 10h14'),
      run: () => split().setMode('h'), checked: () => split()?.mode === 'h' },
    { id: 'view.split.v', label: '세로 나누기', menuLabel: '세로 나누기', noRibbon: true, keepFocus: true,
      tip: '창 나누기: 같은 문서를 왼쪽과 오른쪽 두 창으로 봅니다', icon: icon('M3 4h14v12H3z M10 4v12'),
      run: () => split().setMode('v'), checked: () => split()?.mode === 'v' },
    { id: 'view.split.none', label: '나누기 없음', menuLabel: '나누기 없음', noRibbon: true, keepFocus: true,
      tip: '창 나누기를 끝냅니다', icon: icon('M3 4h14v12H3z'),
      run: () => split().setMode('none'), checked: () => (split()?.mode || 'none') === 'none' },
  ]);
}
