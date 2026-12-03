// Commands of the memo pane (memo.js), 덧말 / 글자 겹치기 (textobj.js) and 상용구 (boilerplate.js). Called from
// defineBuiltins (cmd-defs.js); the placement in menus and ribbon is in cmd-layout.js.

import * as M from './model.js';

export function defineMemoCommands(registry, app) {
  const { toast } = app;
  const say = r => { if (r) toast(r, 'error'); };
  const memoNow = ed => (ed.activeMemo && ed.memos().find(m => m.c === ed.activeMemo)) || ed.memoAround();

  registry.define([
    // ------------------------------------------------------------------ 메모
    { id: 'insert.memo', label: '메모', menuLabel: '메모 넣기', tip: '메모 넣기: 고른 글에 메모를 달고 오른쪽 메모 창에 쓴다', shortcut: 'Ctrl+N, D', keepFocus: true,
      icon: '<path d="M3 4h14v9H9l-4 3v-3H3z M6 7h8 M6 10h5"/>', run: ({ editor }) => say(editor.insertMemo()) },
    { id: 'memo.edit', label: '메모 고치기', keepFocus: true, icon: '<path d="M3 4h14v9H9l-4 3v-3H3z M13 6l-5 5-1 2 2-1 5-5z"/>',
      run: ({ editor }) => { const m = memoNow(editor); if (m) editor.focusMemo(m.c); }, enabled: ctx => !!memoNow(ctx.editor) },
    { id: 'memo.delete', label: '메모 지우기', icon: '<path d="M3 4h14v9H9l-4 3v-3H3z M7 6l6 5 M13 6l-6 5"/>',
      run: ({ editor }) => { const m = memoNow(editor); if (m) editor.removeMemo(m.c); }, enabled: ctx => !!memoNow(ctx.editor) },
    { id: 'memo.prev', label: '이전 메모', icon: '<path d="M3 4h14v9H9l-4 3v-3H3z M10 6v5 M8 8l2-2 2 2"/>',
      run: ({ editor }) => editor.stepMemo(-1), enabled: ctx => ctx.editor.memos().length > 0 },
    { id: 'memo.next', label: '다음 메모', icon: '<path d="M3 4h14v9H9l-4 3v-3H3z M10 6v5 M8 9l2 2 2-2"/>',
      run: ({ editor }) => editor.stepMemo(1), enabled: ctx => ctx.editor.memos().length > 0 },
    { id: 'view.memos', label: '메모 보이기', tip: '오른쪽 메모 창과 쪽 위의 메모 표시를 보이거나 숨긴다', icon: '<path d="M3 4h14v9H9l-4 3v-3H3z M3 17h14"/>',
      run: ({ editor }) => editor.toggleMemos(), checked: ctx => ctx.editor.showMemos, keepFocus: true },

    // ------------------------------------------------- 덧말, 글자 겹치기
    { id: 'insert.dutmal', label: '덧말', menuLabel: '덧말 넣기…', tip: '덧말 넣기: 고른 글 위나 아래에 작은 글자를 단다', shortcut: 'Ctrl+N, T',
      icon: '<path d="M4 6h12 M5 17l5-8 5 8 M6.5 14h7"/>', run: ({ editor }) => editor.openDutmalDialog() },
    { id: 'insert.compose', label: '글자 겹치기', menuLabel: '글자 겹치기…', tip: '글자 겹치기: 글자를 원이나 사각형 안에 겹쳐 쓴다',
      icon: '<circle cx="10" cy="10" r="7"/><path d="M7.5 14l2.5-8 2.5 8 M8.3 11.5h3.4"/>', run: ({ editor }) => editor.openComposeDialog() },

    // ------------------------------------------------------------- 상용구
    { id: 'insert.boilerplate.add', label: '상용구 등록', menuLabel: '상용구 등록…', tip: '상용구 등록: 고른 글을 이름을 붙여 보관한다', shortcut: 'Alt+I',
      icon: '<path d="M5 3h10v14H5z M8 7h4 M8 10h4 M10 13h2"/>', run: ({ editor }) => editor.boilerplateUi?.register(),
      enabled: ctx => !M.collapsed(ctx.editor.sel) && !!ctx.editor.selectionChunks() },
    { id: 'insert.boilerplate', label: '상용구', menuLabel: '상용구…', tip: '상용구 목록: 보관한 글을 캐럿 자리에 넣는다', shortcut: 'Ctrl+F3',
      icon: '<path d="M5 3h10v14H5z M8 7h4 M8 10h4 M8 13h4"/>', run: ({ editor }) => editor.boilerplateUi?.list() },
  ]);
}
