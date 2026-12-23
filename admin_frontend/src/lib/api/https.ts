import { base } from '$app/paths';
import { apiRequest } from './client';

/** Https on the names this machine serves (the core's routes/https.py); the owner's. */
export type Https = {
  on: boolean;
  /** The core's address at https, whether it is on or off. */
  address: string;
  /** When Hiro's certificate ends (ISO); null: there is none, never made or removed. */
  expires: string | null;
  /** The certificate's SHA-256, as a device shows it. */
  fingerprint: string | null;
  /** Why https isn't on as asked, or isn't answering, in words; '' = nothing wrong. */
  problem: string;
};

/** What Set up this device asks before anyone signed in on it. */
export type DeviceSetup = Pick<Https, 'on' | 'address'>;

// The front door takes a new configuration before the core answers: longer than an ordinary call.
const CHANGE_MS = 60_000;

export const getHttps = (signal?: AbortSignal) => apiRequest<Https>('/https', { signal });

export const setHttps = (on: boolean) =>
  apiRequest<Https>('/https', { method: 'POST', body: { on }, timeoutMs: CHANGE_MS });

export const removeHttps = () => apiRequest<Https>('/https', { method: 'DELETE', timeoutMs: CHANGE_MS });

export const getDeviceSetup = (signal?: AbortSignal) => apiRequest<DeviceSetup>('/set-up-device', { signal });

/** The certificate file. A plain link: an iPhone offers to install it only when the browser opens it itself. */
export const CERTIFICATE_URL = `${base}/api/set-up-device/certificate`;

/**
 * Whether this browser opens Hiro at https: it trusts the certificate and reaches the address. A browser never says
 * which of the two failed. A fix: any answer counted, so an antivirus's block page (Bitdefender puts its own in place
 * of a page whose certificate Windows doesn't trust) said the device was set up. Now the answer must be Hiro's.
 */
export async function opensAtHttps(address: string, timeoutMs = 10_000): Promise<boolean> {
  try {
    const answer = await fetch(`${address}/api/set-up-device`, {
      credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(timeoutMs)
    });
    const setup = (await answer.json()) as Partial<DeviceSetup> | null;
    return answer.ok && setup?.on === true && setup.address === address;
  } catch {
    return false;
  }
}
