<script lang="ts">
  /**
   * Settings → General → Https. One switch, off at first, the owner's. Turning it on makes Hiro's certificate when
   * there is none; turning it off keeps the certificate and sends https visitors to http; Remove certificate closes
   * https and asks first, since every device has to be set up again. It acts at once, not with Save. When https goes
   * while this page is open at https, the page moves itself to http.
   */
  import { resolve } from '$app/paths';
  import { ArrowRight, MonitorSmartphone, Trash2 } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Switch } from '$kit/components/ui/switch/index.js';
  import { shortDate } from '$kit/format/time';
  import { Action } from '$kit/state/action.svelte';
  import { Resource } from '$kit/state/resource.svelte';
  import { ask } from '$kit/ui/confirm.svelte';
  import Feedback from '$kit/ui/feedback.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import { getHttps, removeHttps, setHttps, type Https } from '$lib/api/https';
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { atHttp, pageAtHttp } from './https-address';

  // The page hands every section its controller; the switch is not one of the workspace's saved preferences.
  let { ctrl: _ctrl }: { ctrl: PreferencesController } = $props();
  const uid = $props.id();

  // Read again now and then: the core tries a refused https again by itself, and the problem goes when it opens
  const https = new Resource(getHttps, { every: 60_000 });
  const changing = new Action();

  const change = (call: () => Promise<Https>) =>
    changing.run(async () => {
      const now = await call();
      https.set(now);
      const elsewhere = pageAtHttp(window.location.href, now.on);
      if (elsewhere) window.location.replace(elsewhere);
    });

  async function remove() {
    const yes = await ask({
      title: 'Remove the certificate?',
      description:
        'Https closes: saved https links stop opening, and http goes on as it is. To use https again, every device has to be set up again. Remove the old certificate from each device by hand.',
      action: 'Remove certificate',
      danger: true
    });
    if (yes) await change(removeHttps);
  }
</script>

<ResourceView resource={https} quiet errorTitle="Could not read https">
  {#snippet children(now)}
    <div class="grid gap-4 font-sans text-sm">
      <div class="flex items-center gap-3">
        <Switch
          id="{uid}-on"
          disabled={changing.busy}
          bind:checked={() => now.on, (on) => void change(() => setHttps(on))}
        />
        <label for="{uid}-on" class="font-medium">Use https</label>
      </div>

      {#if now.problem}<Notice tone="warning" message={now.problem} />{/if}
      <Feedback action={changing} />

      {#if now.expires}
        <dl class="grid items-center gap-x-6 gap-y-3 sm:grid-cols-[7rem_1fr]">
          <dt class="text-muted-foreground">Address</dt>
          <dd class="flex flex-wrap items-center gap-x-2 gap-y-1 font-mono">
            {#if now.on}
              <span>{now.address}</span>
            {:else}
              <span class="text-muted-foreground">{now.address}</span>
              <ArrowRight class="size-3.5 text-muted-foreground" aria-label="opens" />
              <span>{atHttp(now.address)}</span>
            {/if}
          </dd>

          {#if now.on}
            <dt class="text-muted-foreground">Devices</dt>
            <dd>
              <Button size="sm" variant="outline" href={resolve('/set-up-device')}>
                <MonitorSmartphone size={14} /> Set up this device
              </Button>
            </dd>
          {/if}

          <dt class="text-muted-foreground">Certificate</dt>
          <dd class="flex flex-wrap items-center gap-x-4 gap-y-2">
            <span>Expires {shortDate(now.expires, true)}</span>
            <Button size="sm" variant="outline" class="text-destructive" disabled={changing.busy} onclick={remove}>
              <Trash2 size={14} /> Remove certificate
            </Button>
          </dd>

          <dt class="self-start text-muted-foreground">Fingerprint</dt>
          <dd class="font-mono text-xs break-words">{now.fingerprint}</dd>
        </dl>
      {/if}
    </div>
  {/snippet}
</ResourceView>
