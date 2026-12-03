// 길이 단위 (환경 설정 > 보기 > 단위): the one place that converts HWPUNIT (1/7200 inch) to the unit the person chose
// for the dialogs and back. A dialog shows `fromUnits(u)` in a number field labelled `tr('너비 (mm)')`, reads it back
// with `toUnits(value)` and gives the field `step()`. The unit lives in the browser's settings (js/prefs.js); it is
// never stored in a document. Lengths of the file stay HWPUNIT.

export const UNITS = {
  mm: { label: 'mm', per: 7200 / 25.4, digits: 1, step: 0.1 },
  cm: { label: 'cm', per: 7200 / 2.54, digits: 2, step: 0.01 },
  inch: { label: 'inch', per: 7200, digits: 3, step: 0.001 },
  pt: { label: 'pt', per: 100, digits: 1, step: 0.1 },
  hwpunit: { label: 'HWPUNIT', per: 1, digits: 0, step: 1 },
};

let current = 'mm';

export const unitName = () => current;
export function setUnit(name) {
  if (UNITS[name]) current = name;
  return current;
}

// HWPUNIT -> number in the current unit, rounded to what the dialog shows (0.1 mm and the like).
export const fromUnits = u => Number((u / UNITS[current].per).toFixed(UNITS[current].digits));
// The same with one more digit (the object dialog shows 0.01 mm).
export const fromUnitsFine = u => Number((u / UNITS[current].per).toFixed(UNITS[current].digits + (UNITS[current].digits ? 1 : 0)));
// number in the current unit -> HWPUNIT (whole)
export const toUnits = v => Math.round(Number(v) * UNITS[current].per);
// A length given in mm, in the current unit (for the limits and defaults of a field).
export const fromMm = v => fromUnits(v * 7200 / 25.4);
export const label = () => UNITS[current].label;
export const step = () => UNITS[current].step;
// A label written for mm ("너비 (mm)", "굵기(mm)") in the current unit.
export const tr = text => text.replace(/\bmm\b/g, UNITS[current].label);
// A length with its unit, for texts ("본문 너비 170 mm").
export const show = u => `${fromUnits(u)} ${UNITS[current].label}`;
