// Where a page goes when https closes under it, and why a page opened at http can't record.
import type { DeviceSetup } from '$lib/api/https';

/** The same address at http. */
export const atHttp = (address: string) => address.replace(/^https:/, 'http:');

/** Where this page must go now that https is off or removed: itself at http; null when it isn't open at https. */
export function pageAtHttp(href: string, on: boolean): string | null {
  return !on && href.startsWith('https:') ? atHttp(href) : null;
}

/** Why the chat can't record here: browsers give a page the microphone only at https (or on this very computer). */
export type CantRecord = {
  message: string;
  /** Https is on, so setting this device up is the way to record. */
  setUp: boolean;
};

/** `setup` is null when the core didn't answer. */
export function cantRecord(origin: string, setup: DeviceSetup | null): CantRecord {
  const why = `This page is open at ${origin}, and browsers record only at https.`;
  if (setup?.on) return { message: `${why} Set up this device to open ${setup.address}.`, setUp: true };
  if (setup) return { message: `${why} Https is off: the owner can turn it on in Settings.`, setUp: false };
  return { message: why, setUp: false };
}
