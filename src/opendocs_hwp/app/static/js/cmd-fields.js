// Commands of the computed fields (docfields.js), 상호 참조 (xref.js), 찾아보기 (indexing.js) and the table 계산식
// (tableformula.js). Called from defineBuiltins (cmd-defs.js); the placement is in cmd-layout.js.

export function defineFieldCommands(registry, app) {
  const { toast } = app;
  void toast;
  registry.define([
    { id: 'insert.field', noRibbon: true, label: '필드 입력', menuLabel: '필드 입력…', keepFocus: true,
      tip: '필드 입력: 문서 요약·사용자 정보·현재 날짜/시간·파일 이름/경로·만든 날짜를 자동으로 바뀌는 필드로 넣습니다',
      icon: '<path d="M3 5h14v10H3z M6 8h8 M6 11h5"/>', run: ({ editor }) => editor.fieldsUi.field() },
    { id: 'insert.xref', noRibbon: true, label: '상호 참조', menuLabel: '상호 참조…', keepFocus: true,
      tip: '상호 참조: 책갈피·표/그림 번호·각주·제목의 쪽 번호, 번호, 내용, 위/아래를 가져옵니다 (⌘/Ctrl+클릭: 이동)',
      icon: '<path d="M4 4h7v4H4z M9 12h7v4H9z M7.5 8v2.5h4V12 M13 7l2 2-2 2"/>', run: ({ editor }) => editor.xrefUi.dialog() },
    { id: 'insert.indexmark', noRibbon: true, label: '찾아보기 표시', menuLabel: '찾아보기 표시…', keepFocus: true,
      tip: '찾아보기 표시: 캐럿 자리를 찾아보기에 올릴 말로 표시합니다 (첫째 키, 둘째 키)',
      icon: '<path d="M5 3h8l3 3v11H5z M8 9h5 M8 12h5 M8 6h2"/>', run: ({ editor }) => editor.indexUi.mark() },
    { id: 'insert.index', noRibbon: true, label: '찾아보기 만들기', menuLabel: '찾아보기 만들기…', keepFocus: true,
      tip: '찾아보기 만들기: 찾아보기 표시를 모아 가나다·ABC 순으로 쪽 번호와 함께 캐럿 자리에 넣습니다',
      icon: '<path d="M4 4h12 M4 8h5 M12 8h4 M4 12h7 M13 12h3 M4 16h4"/>', run: ({ editor }) => editor.indexUi.make() },
    { id: 'insert.indexrefresh', label: '찾아보기 새로 고침', noRibbon: true,
      tip: '찾아보기 새로 고침: 찾아보기 표시와 쪽 번호를 다시 맞춥니다',
      icon: '<path d="M16 10a6 6 0 11-2-4.5 M16 3v4h-4 M8 8h4 M8 12h3"/>', run: ({ editor }) => editor.indexUi.refresh() },
    { id: 'field.refresh', label: '필드 새로 고침', noRibbon: true, shortcut: 'Mod+F9',
      tip: '필드 새로 고침: 날짜·파일 경로·문서 요약·사용자 정보·계산식·상호 참조를 다시 만듭니다',
      icon: '<path d="M16 10a6 6 0 11-2-4.5 M16 3v4h-4 M7 8h6 M7 12h4"/>', run: ({ editor }) => editor.fieldsUi.refresh() },
    { id: 'table.formula', noRibbon: true, label: '계산식', menuLabel: '계산식…', keepFocus: true,
      tip: '계산식: 이 칸에 =SUM(ABOVE) 같은 계산식 필드를 넣습니다. 참조한 칸이 바뀌면 결과도 바뀝니다',
      icon: '<path d="M5 4h10 M5 16h10 M5 4l6 6-6 6"/>', run: ({ editor }) => editor.tableFormulaUi.dialog(),
      enabled: ctx => ctx.ts.inTable },
  ]);
}
