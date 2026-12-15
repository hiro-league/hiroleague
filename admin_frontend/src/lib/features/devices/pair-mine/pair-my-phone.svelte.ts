// Ground B: each person pairs their own phone, signed in as themself (only an owner pairs one for someone else). This
// is the button's state for someone whose role opens no Devices page: a code for their own phone, nothing else.
import { errorMessage } from '$kit/api/client';
import { toClipboard } from '$kit/ui/copy';
import { Action } from '$kit/state/action.svelte';
import { generateDevicePairingCode, type DevicePairingData } from '$lib/api/devices';

export class PairMyPhone {
  pairing = $state<DevicePairingData | null>(null);
  copied = $state(false);
  readonly action = new Action();

  /** A code for the signed-in person's own phone: the backend names them. */
  open = () =>
    void this.action.run(async () => {
      this.pairing = await generateDevicePairingCode('');
    });

  closePairing = () => {
    this.pairing = null;
    this.copied = false;
  };

  copyPairingPayload = async () => {
    if (!this.pairing) return;
    try {
      await toClipboard(this.pairing.qr_payload);
      this.copied = true;
    } catch (e) {
      this.action.error = `The pairing message couldn't be copied: ${errorMessage(e)}`;
    }
  };
}
