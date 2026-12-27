// 글자 방향 (가로, 세로 - 영문 눕힘, 세로 - 영문 세움) of the cells and the text box at the caret: the menu commands and
// the values the 표/셀 속성 and 개체 속성 dialogs offer. Layout and drawing: js/vertical.js.

import * as M from './model.js';
import { isVertical, VERTICAL, VERTICAL_ALL } from './vertical.js';

// ['' is 가로]
export const TEXT_DIRS = [['', '가로'], [VERTICAL, '세로 (영문 눕힘)'], [VERTICAL_ALL, '세로 (영문 세움)']];

export const textDirOf = list => (isVertical(list?.textDir) ? list.textDir : '');

// The lists of `item` with the direction set on those `pick` chooses (not on captions); their stored lines go.
export const turnLists = (item, value, pick = () => true) => item.lists.map((l, k) => (l.caption || !pick(k)
  ? l : { ...l, textDir: value, paragraphs: l.paragraphs.map(p => ({ ...p, lines: null })) }));

const itemOf = (doc, ctrl) => {
  const at = M.indexOf(doc).ctrls.get(ctrl);
  return at ? M.paragraphsOf(doc, at.list)[at.para]?.items[at.item] : null;
};

const boxLists = item => (item?.kind === 'shape' ? (item.lists || []).filter(l => !l.caption) : []);

const methods = {
  // What 글자 방향 applies to: {box: item, list: index | null} (the selected or surrounding text box), {cell: true} or
  // null.
  textDirTarget() {
    if (this.cellSel) return { cell: true };
    const selected = this.selectedObject?.()?.item;
    if (boxLists(selected).length) return { box: selected, list: null };
    const m = /^(.*):(\d+)$/.exec(this.sel.focus.list);
    if (!m) return null;
    const item = itemOf(this.doc, m[1]);
    if (item?.kind === 'table') return { cell: true };
    if (item?.kind === 'shape' && !item.lists[Number(m[2])]?.caption) return { box: item, list: Number(m[2]) };
    return null;
  },

  // The direction at the caret ('' horizontal), or null where there is nothing to turn.
  textDirection() {
    const t = this.textDirTarget();
    if (!t) return null;
    if (t.box) return textDirOf(t.list === null ? boxLists(t.box)[0] : t.box.lists[t.list]);
    const target = this.propsTarget();
    return target ? textDirOf(target.cells[0]) : null;
  },

  // Turn the text of the cells (the block or the caret cell) or of the text box; one undo step.
  setTextDirection(value) {
    if (this.readOnly) return '읽기 전용 문서입니다.';
    const t = this.textDirTarget();
    if (!t) return '표의 셀이나 글상자에서 쓸 수 있습니다.';
    if (t.cell) return this.applyTableProps({ cell: { textDir: value } });
    this.setObject(t.box.c, { textDir: value, textList: t.list });
    return true;
  },
};

export const installTextDir = Editor => Object.assign(Editor.prototype, methods);

export function defineTextDirCommands(registry) {
  const icon = { '': 'M3 5h14 M3 10h14 M3 15h9', [VERTICAL]: 'M15 3v14 M10 3v14 M5 3v9', [VERTICAL_ALL]: 'M15 3v14 M10 3v14 M3 5h4 M3 9h4' };
  registry.define(TEXT_DIRS.map(([value, name]) => ({
    id: `format.textdir.${value ? value.toLowerCase() : 'horizontal'}`, noRibbon: true, label: `글자 방향: ${name}`, menuLabel: name,
    tip: `셀·글상자의 글자 방향: ${name}`, icon: `<path d="${icon[value]}"/>`,
    run: ({ editor }) => editor.setTextDirection(value),
    enabled: ({ editor }) => !editor.readOnly && !!editor.textDirTarget(),
    checked: ({ editor }) => editor.textDirection() === value,
  })));
}
