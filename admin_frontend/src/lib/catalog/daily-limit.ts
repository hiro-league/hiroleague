/**
 * Every profile's daily limit (Ground B, phase 5): what an AI, voice, embedding, reranker or image profile may spend a
 * day before its calls stop until midnight. Every profile has one and it can't be emptied; a new profile starts at
 * DAILY_LIMIT_DEFAULT (the backend's `defaults.DAILY_LIMIT_DEFAULT`), and a limit above DAILY_LIMIT_WARN is
 * questioned. Pure: no Svelte, no I/O.
 */

export const DAILY_LIMIT_DEFAULT = 1;
export const DAILY_LIMIT_WARN = 20;

/** Why the value can't be saved as a daily limit, or null when it can. */
export function dailyLimitProblem(value: number | null | undefined): string | null {
  return typeof value === 'number' && Number.isFinite(value) && value > 0 ? null : 'Set a daily limit above $0.';
}

/** A word of caution for a limit that is a lot for one day, or null. */
export function dailyLimitWarning(value: number | null | undefined): string | null {
  return typeof value === 'number' && value > DAILY_LIMIT_WARN
    ? `Over $${DAILY_LIMIT_WARN} a day: check it's what you want.`
    : null;
}
