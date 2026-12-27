/** Which way a text reads. Pure, tested in text-direction.test.ts. */

export type Direction = 'rtl' | 'ltr';

/** Hebrew, Arabic and their neighbours, with their presentation forms. */
const RIGHT_TO_LEFT = /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]/;
/** From this share of right-to-left words on, the text reads right to left: Arabic often borrows English words, English
 * hardly ever borrows Arabic ones. */
const SHARE = 0.4;

/** Judged by all its words, never by its first letter as the browser's own `dir="auto"` does: an Arabic line about an
 * English title often starts with that title. Links don't count. null: no words to tell by (an emoji, a number). */
export function textDirection(text: string): Direction | null {
  const words = text.replace(/https?:\/\/\S+/gi, ' ').match(/\p{L}[\p{L}\p{M}]*/gu);
  if (!words) return null;
  const rtl = words.filter((w) => RIGHT_TO_LEFT.test(w)).length;
  return rtl / words.length >= SHARE ? 'rtl' : 'ltr';
}

/** An item of a list reads the list's way, so its mark and its words stay on the list's side, unless it holds no word
 * of that direction at all (an English title in an Arabic list). */
export function itemDirection(text: string, list: Direction): Direction {
  const words = text.replace(/https?:\/\/\S+/gi, ' ').match(/\p{L}[\p{L}\p{M}]*/gu) ?? [];
  const ofList = words.some((w) => RIGHT_TO_LEFT.test(w) === (list === 'rtl'));
  return ofList || !words.length ? list : list === 'rtl' ? 'ltr' : 'rtl';
}
