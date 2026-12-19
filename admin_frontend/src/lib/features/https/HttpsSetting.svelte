<script lang="ts">
  /**
   * mockup (Https for the house names, phase 1): Settings → General → Https. One switch, off at first. Turning it on
   * makes Hiro's certificate; turning it off keeps the certificate and sends https visitors to http; Remove
   * certificate closes https and asks first, since every device has to be set up again. It acts at once, not with Save.
   */
  import { resolve } from '$app/paths';
  import { ArrowRight, MonitorSmartphone, Trash2 } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Switch } from '$kit/components/ui/switch/index.js';
  import { shortDate } from '$kit/format/time';
  import { ask } from '$kit/ui/confirm.svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { httpsMock as https } from './https-mock.svelte';

  // The page hands every section its controller; the switch is not one of the workspace's saved preferences.
  let { ctrl: _ctrl }: { ctrl: PreferencesController } = $props();
  const uid = $props.id();

  async function remove() {
    const yes = await ask({
      title: 'Remove the certificate?',
      description:
        'Https closes: saved https links stop opening, and http goes on as it is. To use https again, every device has to be set up again. Remove the old certificate from each device by hand.',
      action: 'Remove certificate',
      danger: true
    });
    if (yes) await https.remove();
  }
</script>

<div class="grid gap-4 font-sans text-sm">
  <div class="flex items-center gap-3">
    <Switch
      id="{uid}-on"
      disabled={https.busy}
      bind:checked={() => https.on, (on) => void https.set(on)}
    />
    <label for="{uid}-on" class="font-medium">Use https</label>
    <MockupBadge />
  </div>

  {#if https.expires}
    <dl class="grid items-center gap-x-6 gap-y-3 sm:grid-cols-[7rem_1fr]">
      <dt class="text-muted-foreground">Address</dt>
      <dd class="flex flex-wrap items-center gap-x-2 gap-y-1 font-mono">
        {#if https.on}
          <span>{https.https}</span>
        {:else}
          <span class="text-muted-foreground">{https.https}</span>
          <ArrowRight class="size-3.5 text-muted-foreground" aria-label="opens" />
          <span>{https.http}</span>
        {/if}
      </dd>

      {#if https.on}
        <dt class="text-muted-foreground">Devices</dt>
        <dd>
          <Button size="sm" variant="outline" href={resolve('/set-up-device')}>
            <MonitorSmartphone size={14} /> Set up this device
          </Button>
        </dd>
      {/if}

      <dt class="text-muted-foreground">Certificate</dt>
      <dd class="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span>Expires {shortDate(https.expires, true)}</span>
        <Button size="sm" variant="outline" class="text-destructive" disabled={https.busy} onclick={remove}>
          <Trash2 size={14} /> Remove certificate
        </Button>
      </dd>

      <dt class="self-start text-muted-foreground">Fingerprint</dt>
      <dd class="font-mono text-xs break-words">{https.fingerprint}</dd>
    </dl>
  {/if}
</div>
