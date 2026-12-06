<script lang="ts">
  /** Ground B: "Pair my phone" for someone whose role opens no Devices page. The code pairs their own phone only. */
  import { Smartphone } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import Feedback from '$kit/ui/feedback.svelte';
  import Panel from '$kit/ui/panel.svelte';
  import DevicePairingDialog from '../dialogs/DevicePairingDialog.svelte';
  import { PairMyPhone } from './pair-my-phone.svelte';

  const ctrl = new PairMyPhone();
</script>

<Panel class="flex flex-wrap items-center justify-between gap-3">
  <div class="grid gap-0.5">
    <h2 class="font-sans text-base font-semibold">Your phone</h2>
    <span class="font-sans text-xs text-muted-foreground">Chat with Hiro from the phone app</span>
  </div>
  <div class="grid justify-items-end gap-1">
    <Button disabled={ctrl.action.busy} onclick={ctrl.open}>
      <Smartphone size={15} /> Pair my phone
    </Button>
    <Feedback action={ctrl.action} />
  </div>
</Panel>

<DevicePairingDialog {ctrl} />
