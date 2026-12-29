export const POLL_INTERVAL_MS = 1000;
/** The newest messages read again at each poll: Hiro's emoji can land on the person's message a little after the reply to
 *  it, with another message or two already under it. */
export const RECENT_RESYNC_K = 4;
/** At most this many messages that wait for their link's card are read again with the recent ones (the server takes 16 in all). */
export const AWAITING_CARD_K = 10;
export const TAIL_LIMIT = 50;
export const BACKOFF_STEPS_MS = [2000, 5000, 15000, 30000] as const;
/** Longer than this without reading the chat (failed polls, the computer asleep) and nobody was watching it. A couple
 *  of failed polls in a row stay under it. */
export const WATCH_BREAK_MS = 10_000;
export const LIVE_UPDATES_PAUSED_AFTER_FAILURES = 5;
