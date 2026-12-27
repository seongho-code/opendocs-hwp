// Where the commands (cmd-defs.js) appear: the menu bar, the ribbon tabs and the compact format row.
//
// A menu item is a command id, '-' (separator) or {label, items} (a submenu). A ribbon / format-row item is a
// command id or {html} (a widget such as a select: its element ids stay as they were).

export const MENUS = [
  { label: '파일', items: [{ label: '새 문서', items: ['file.new', 'file.templates', '-', 'file.templateSave'] }, 'file.open', '-',
    'file.save', 'file.saveas', 'file.close', '-', 'file.docinfo', 'file.history', 'page.setup', '-', 'file.preview', 'file.print', 'file.pdf'] },
  { label: '편집', items: ['edit.undo', 'edit.redo', '-', 'edit.cut', 'edit.copy', 'edit.paste', 'edit.selectall', '-',
    'edit.find', 'edit.replace', 'edit.findnext', 'edit.findprev', 'edit.goto', '-', 'edit.hanja', 'edit.hangul', '-', 'edit.pastespecial', 'edit.clearctrl'] },
  { label: '보기', items: [
    { label: '확대 배율', items: ['view.zoom.50', 'view.zoom.75', 'view.zoom.100', 'view.zoom.125', 'view.zoom.150', 'view.zoom.200', '-',
      'view.zoom.page', 'view.zoom.fit', 'view.zoom.two', 'view.zoom.multi'] },
    '-', 'view.ruler', 'view.pageoutline', 'view.marks', 'view.parabreaks', 'view.transparent', '-',
    'view.grid', 'view.gridsnap', 'view.gridsize', '-', 'view.pane', 'view.reading', '-',
    { label: '창 나누기', items: ['view.split.h', 'view.split.v', 'view.split.none'] }] },
  { label: '입력', items: [
    'insert.table', 'insert.picture', 'insert.equation', 'insert.chart', 'insert.video', 'insert.ole',
    { label: '도형', items: ['insert.line', 'insert.rect', 'insert.ellipse', 'insert.textbox', 'insert.arc', 'insert.polygon',
      'insert.curve', 'insert.textart', 'insert.connect'] },
    'insert.drawlib', 'insert.drawlib.save',
    { label: '양식 개체', items: ['insert.form.check', 'insert.form.radio', 'insert.form.button', 'insert.form.edit',
      'insert.form.combo', 'insert.form.list', 'insert.form.scroll'] },
    '-', 'insert.link', 'insert.bookmark', 'insert.click', 'insert.comment', '-', 'insert.charmap', 'edit.hanja', 'edit.hangul', 'insert.date', 'insert.field', 'insert.xref', 'insert.indexmark', '-',
    { label: '메모', items: ['insert.memo', 'memo.edit', 'memo.delete', '-', 'memo.prev', 'memo.next', 'view.memos'] },
    'insert.dutmal', 'insert.compose', { label: '상용구', items: ['insert.boilerplate.add', 'insert.boilerplate'] }, '-',
    'insert.footnote', 'insert.endnote', '-', 'insert.toc', 'insert.tocrefresh', 'insert.index', 'insert.indexrefresh', '-', 'field.refresh', '-', 'insert.file'] },
  { label: '서식', items: [
    'format.char', 'format.para', 'format.tabs',
    { label: '스타일', items: ['format.style', 'format.style.import', 'format.style.export'] }, '-',
    'format.copyshape', 'format.changecase', 'format.dropcap',
    { label: '글자 방향', items: ['format.textdir.horizontal', 'format.textdir.vertical', 'format.textdir.verticalall'] }, '-',
    'format.bold', 'format.italic', 'format.underline', 'format.strike', 'format.sup', 'format.sub', '-',
    'format.bigger', 'format.smaller', '-',
    { label: '정렬', items: ['format.justify', 'format.left', 'format.center', 'format.right', 'format.distribute'] },
    'format.bullet', 'format.number', 'format.leveldown', 'format.levelup', '-',
    'format.numdlg', 'format.outlinedlg', 'format.bulletdlg', 'format.check',
    { label: '개요 수준', items: ['format.outline.1', 'format.outline.2', 'format.outline.3', 'format.outline.4', 'format.outline.5',
      'format.outline.6', 'format.outline.7', '-', 'format.outline.0'] }, '-',
    'format.noshade', '-',
    { label: '개체', items: ['format.object', 'ole.save', 'ole.replace', 'chart.data', 'chart.format', 'chart.swap', 'chart.refresh', 'chart.unlink', 'format.select', 'format.group', 'format.ungroup', 'format.textbox.link', 'format.textbox.unlink',
      { label: '맞춤·배분', items: ['format.arrange.left', 'format.arrange.center', 'format.arrange.right', '-', 'format.arrange.top',
        'format.arrange.middle', 'format.arrange.bottom', '-', 'format.arrange.hspace', 'format.arrange.vspace', '-',
        'format.arrange.samew', 'format.arrange.sameh', 'format.arrange.samesize'] }, '-',
      'format.front', 'format.forward', 'format.backward', 'format.back', '-', 'format.rot90', 'format.fliph', 'format.flipv'] }] },
  { label: '쪽', items: [
    'page.setup', 'page.border', 'page.watermark', 'page.watermarkDel', 'page.manuscript', '-', 'page.break', 'page.section', 'page.columns', 'page.colbreak', 'page.colsplit', '-',
    'page.header', 'page.footer', 'page.furnitureDel', 'page.number', '-', 'page.newnum', 'page.hide', 'page.noteShape', 'page.lineNumbers', '-',
    'page.master', 'page.masterClose', 'page.masterDel', 'page.masterParent', '-', 'page.copy', 'page.delete'] },
  { label: '보안', items: ['security.password', 'security.distribution', '-', 'security.privacy', 'security.privacy.save', '-', 'file.history', 'file.recover'] },
  { label: '검토', items: [
    'review.record', '-', 'review.accept', 'review.reject', 'review.acceptAll', 'review.rejectAll', '-',
    { label: '변경 내용 표시', items: ['review.view.all', 'review.view.final', 'review.view.original'] },
    'review.author', '-', 'review.compare', 'review.changes', '-', 'insert.comment', 'insert.memo', 'view.memos'] },
  { label: '도구', items: ['insert.charmap', 'insert.date', '-',
    { label: '메일 머지', items: ['merge.field', 'merge.fieldDel', '-', 'merge.make', 'merge.preview'] }, 'tools.labels', '-',
    'view.marks', 'file.docinfo', 'tools.scripts', '-', 'tools.sortparas', 'tools.blockcalc', '-', 'tools.spell', 'tools.spell.toggle', 'tools.spell.words', '-', 'tools.autocorrect', 'tools.autocorrect.toggle', '-',
    'macro.record', 'macro.stop', 'macro.run', { label: '매크로 칸', items: ['macro.slot1', 'macro.slot2', 'macro.slot3', 'macro.slot4', 'macro.slot5', 'macro.slot6', 'macro.slot7', 'macro.slot8', 'macro.slot9', 'macro.slot10'] }, '-',
    'tools.prefs', 'tools.shortcuts'] },
  { label: '표', items: [
    'insert.table', 'table.toTable', '-',
    'table.rowAbove', 'table.rowBelow', 'table.colLeft', 'table.colRight', 'table.delRow', 'table.delCol', 'table.delTable', '-',
    'table.cellBlock', 'table.merge', 'table.split', '-',
    'table.noFill', 'table.borderOn', 'table.borderOff', '-',
    'table.props', 'table.grid', 'table.equalW', 'table.equalH', '-',
    'table.splitTable', 'table.joinTable', '-',
    'table.sum', 'table.avg', 'table.prod', 'table.formula', 'table.sort', '-',
    'table.style', 'table.fill', { label: '뒤집기', items: ['table.flipH', 'table.flipV', 'table.transpose'] },
    { label: '숫자 서식', items: ['table.comma', 'table.uncomma', 'table.numfmt'] }, 'table.chart', '-', 'table.toText'] },
  // 창: the open documents (js/doctabs.js). The split view is in 보기.
  { label: '창', items: ['window.list', 'window.next', 'window.prev', '-', 'file.close', 'window.closeothers'] },
  // 도움말: the notices (한컴 공개 문서 참고, licence, trademarks; js/cmd-help.js)
  { label: '도움말', items: ['tools.shortcuts', '-', 'help.about'] },
];

const FILL = `<label class="swatch" title="셀 배경색"><svg viewBox="0 0 20 20"><path d="M4 16h12 M6 12l4-8 4 8z" /></svg><span class="bar" id="tb-fill-bar"></span><input type="color" id="tb-fill" value="#ffff99"></label>`;
const CONN_TYPE = `<select id="sb-conn-type" title="연결선 종류" aria-label="연결선 종류"></select>`;
const APPLY = `<label class="rb-field" title="머리말/꼬리말이 적용될 쪽">쪽 종류
  <select id="fb-apply"><option value="BOTH">양쪽</option><option value="ODD">홀수쪽</option><option value="EVEN">짝수쪽</option></select></label>`;
const TRACK_VIEW = `<label class="rb-field" title="변경 내용 표시">변경 내용 표시
  <select id="tr-view" title="변경 내용 표시"><option value="all">최종본 및 변경 내용</option><option value="final">최종본</option><option value="original">원본</option></select></label>`;
const PIC_FILE = `<input type="file" id="pic-file" accept="image/png,image/jpeg,image/gif,image/bmp,.png,.jpg,.jpeg,.gif,.bmp" hidden>`;

// `context`: a tab that shows only while its predicate (see ribbon.js CONTEXT_TABS) holds.
export const RIBBON_TABS = [
  { id: 'home', label: '기본', groups: [
    { label: '클립보드', items: ['edit.paste', 'edit.cut', 'edit.copy'] },
    { label: '파일', items: ['file.new', 'file.open', 'file.save', 'file.saveas', 'file.print'] },
    { label: '편집', items: ['edit.undo', 'edit.redo', 'edit.find', 'edit.replace', 'edit.selectall'] },
    { label: '글자·문단', items: ['format.char', 'format.para', 'format.style'] },
  ] },
  { id: 'insert', label: '입력', groups: [
    { label: '표', items: ['insert.table', 'table.toTable'] },
    { label: '개체', items: ['insert.picture', 'insert.equation', 'insert.chart', { html: PIC_FILE }] },
    { label: '그리기', items: ['insert.line', 'insert.rect', 'insert.ellipse', 'insert.textbox', 'insert.arc', 'insert.polygon',
      'insert.curve', 'insert.textart', 'insert.connect', { html: CONN_TYPE }] },
    { label: '넣기', items: ['insert.link', 'insert.bookmark', 'insert.click', 'insert.comment'] },
    { label: '문자', items: ['insert.charmap', 'insert.date', 'insert.dutmal', 'insert.compose', 'insert.boilerplate.add', 'insert.boilerplate'] },
    { label: '주석', items: ['insert.footnote', 'insert.endnote', 'page.noteShape'] },
    { label: '차례', items: ['insert.toc', 'insert.tocrefresh'] },
  ] },
  { id: 'format', label: '서식', groups: [
    { label: '모양', items: ['format.char', 'format.para', 'format.tabs', 'format.style'] },
    { label: '쪽 꾸미기', items: ['page.border'] },
    { label: '번호·글머리표', items: ['format.numdlg', 'format.outlinedlg', 'format.bulletdlg'] },
  ] },
  { id: 'page', label: '쪽', groups: [
    { label: '쪽 모양', items: ['page.setup', 'page.border', 'page.hide'] },
    { label: '나누기', items: ['page.break', 'page.section', 'page.colbreak', 'page.colsplit'] },
    { label: '다단', items: ['page.columns'] },
    { label: '머리말/꼬리말', items: [{ html: APPLY }, 'page.header', 'page.footer', 'page.furnitureDel'] },
    { label: '번호', items: ['page.number', 'page.newnum', 'page.noteShape', 'page.lineNumbers'] },
    { label: '바탕쪽', items: ['page.master', 'page.masterParent'] },
  ] },
  { id: 'master', label: '바탕쪽', context: 'master', groups: [
    { label: '바탕쪽', items: ['page.masterClose', 'page.masterDel', 'page.master', 'page.masterParent'] },
    { label: '넣기', items: ['insert.table', 'insert.picture', 'insert.line', 'insert.rect', 'insert.ellipse', 'insert.textbox'] },
  ] },
  { id: 'review', label: '검토', groups: [
    { label: '변경 내용 기록', items: ['review.record', { html: TRACK_VIEW }, 'review.author'] },
    { label: '변경 내용', items: ['review.accept', 'review.reject', 'review.acceptAll', 'review.rejectAll'] },
    { label: '메모', items: ['insert.memo', 'memo.edit', 'memo.delete', 'memo.prev', 'memo.next', 'view.memos'] },
  ] },
  { id: 'view', label: '보기', groups: [
    { label: '확대/축소', items: ['view.zoom.100', 'view.zoom.page', 'view.zoom.fit', 'view.zoom.two', 'view.zoom.multi'] },
    { label: '화면 구성', items: ['view.ruler', 'view.pageoutline', 'view.marks', 'view.pane', 'view.reading'] },
    { label: '이동·정보', items: ['edit.goto', 'file.docinfo'] },
  ] },
  { id: 'table', label: '표', context: 'table', groups: [
    { label: '줄/칸', items: ['table.rowAbove', 'table.rowBelow', 'table.colLeft', 'table.colRight', 'table.delRow', 'table.delCol'] },
    { label: '셀', items: ['table.cellBlock', 'table.merge', 'table.split'] },
    { label: '꾸미기', items: [{ html: FILL }, 'table.noFill', 'table.borderOn', 'table.borderOff'] },
    { label: '속성', items: ['table.props', 'table.grid', 'table.equalW', 'table.equalH'] },
    { label: '계산', items: ['table.sum', 'table.avg', 'table.prod', 'table.sort'] },
    { label: '모양', items: ['table.style', 'table.fill', 'table.chart'] },
    { label: '표', items: ['table.splitTable', 'table.joinTable', 'table.toText', 'table.delTable'] },
  ] },
  { id: 'object', label: '그리기/개체', context: 'object', groups: [
    { label: '선택', items: ['format.select', 'format.group', 'format.ungroup'] },
    { label: '순서', items: ['format.front', 'format.forward', 'format.backward', 'format.back'] },
    { label: '맞춤', items: ['format.arrange.left', 'format.arrange.center', 'format.arrange.right', 'format.arrange.top',
      'format.arrange.middle', 'format.arrange.bottom', 'format.arrange.hspace', 'format.arrange.vspace', 'format.arrange.samew',
      'format.arrange.sameh', 'format.arrange.samesize'] },
    { label: '회전', items: ['format.rot90', 'format.fliph', 'format.flipv'] },
    { label: '글상자', items: ['format.textbox.link', 'format.textbox.unlink'] },
    { label: '속성', items: ['format.object'] },
    { label: '차트', items: ['chart.data', 'chart.format', 'chart.swap', 'chart.refresh', 'chart.unlink'] },
  ] },
];

// The compact row under the ribbon, always visible. Groups are arrays.
export const FORMAT_ROW = [
  [{ html: '<select id="fmt-style" class="w-style" title="스타일"></select>' }],
  [{ html: '<input id="fmt-face" class="w-face" list="fmt-faces" title="글꼴" spellcheck="false" autocomplete="off"><datalist id="fmt-faces"></datalist>' },
    { html: '<input id="fmt-size" class="w-size" type="number" min="1" max="4096" step="0.5" list="fmt-sizes" title="글자 크기(pt)"><datalist id="fmt-sizes"><option value="8"><option value="9"><option value="10"><option value="11"><option value="12"><option value="14"><option value="16"><option value="18"><option value="20"><option value="24"><option value="28"><option value="32"><option value="36"><option value="48"><option value="72"></datalist>' },
    'format.bigger', 'format.smaller'],
  ['format.bold', 'format.italic', 'format.underline', 'format.strike', 'format.sup', 'format.sub'],
  [{ html: '<label class="swatch" title="글자 색"><span class="glyph">가</span><span class="bar" id="fmt-color-bar"></span><input type="color" id="fmt-color" value="#000000"></label>' },
    { html: '<label class="swatch" title="형광펜"><svg viewBox="0 0 20 20"><path d="M4 15l2-5 7-7 3 3-7 7z M4 15l3 1" /></svg><span class="bar" id="fmt-shade-bar"></span><input type="color" id="fmt-shade" value="#ffff00"></label>' },
    'format.noshade'],
  ['format.justify', 'format.left', 'format.center', 'format.right', 'format.distribute'],
  ['format.bullet', 'format.bulletmenu', 'format.number', 'format.numbermenu', 'format.leveldown', 'format.levelup'],
  [{ html: '<label class="inline-label" title="줄 간격">줄 간격 <select id="fmt-line"><option value="100">100%</option><option value="130">130%</option><option value="150">150%</option><option value="160">160%</option><option value="180">180%</option><option value="200">200%</option><option value="250">250%</option><option value="300">300%</option><option value="other" hidden>기타</option></select></label>' }],
];
