/** How long a voice message is so far, its pauses left out. Times are `performance.now()`'s. Pure, tested in
 * recording-clock.test.ts. */

export type RecordingClock = {
  startedAt: number;
  /** When the pause going on began; null while it records. */
  pausedAt: number | null;
  /** All the earlier pauses together. */
  pausedMs: number;
};

export const startClock = (now: number): RecordingClock => ({ startedAt: now, pausedAt: null, pausedMs: 0 });

export const pauseClock = (c: RecordingClock, now: number): RecordingClock =>
  c.pausedAt === null ? { ...c, pausedAt: now } : c;

export const resumeClock = (c: RecordingClock, now: number): RecordingClock =>
  c.pausedAt === null ? c : { ...c, pausedAt: null, pausedMs: c.pausedMs + (now - c.pausedAt) };

export const recordedMs = (c: RecordingClock, now: number): number =>
  Math.max(0, (c.pausedAt ?? now) - c.startedAt - c.pausedMs);

/** "0:08", "12:30". */
export function recordedLabel(ms: number): string {
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}
