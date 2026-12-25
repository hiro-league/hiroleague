/** The person's own words among the voice hints: one line each, and capitals don't make another word (as the core reads
 * them, services/stt/hints.py). */
export const sameHintWord = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();

export function addHintWord(words: string[], typed: string): string[] {
  const word = typed.trim().replace(/\s+/g, ' ');
  return !word || words.some((w) => sameHintWord(w, word)) ? words : [...words, word];
}
