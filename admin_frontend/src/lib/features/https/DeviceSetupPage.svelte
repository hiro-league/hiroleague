<script lang="ts">
  /**
   * Set up this device: the steps that make the device in hand trust Hiro's certificate, then a check that it worked.
   * It has no menu and asks for no sign-in: a phone needs it before anyone signed in on it. While https is off there
   * is nothing to download.
   */
  import { base, resolve } from '$app/paths';
  import { ArrowLeft, ChevronRight, Download, ShieldCheck } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Action } from '$kit/state/action.svelte';
  import { Resource } from '$kit/state/resource.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import { CERTIFICATE_URL, getDeviceSetup, opensAtHttps } from '$lib/api/https';
  import { DEVICE_STEPS, DEVICES, LIMIT_WARNING, deviceOf, type DeviceKind } from './device-steps';

  const setup = new Resource(getDeviceSetup);
  let device = $state<DeviceKind>(deviceOf(navigator.userAgent, navigator.maxTouchPoints));
  /** What the last check found; null: not checked since the steps were picked. */
  let opens = $state<boolean | null>(null);
  const checking = new Action();

  const check = (address: string) =>
    checking.run(async () => {
      opens = await opensAtHttps(address);
    });

  function pick(next: DeviceKind) {
    device = next;
    opens = null;
  }
</script>

<svelte:head><title>Set up this device</title></svelte:head>

<main class="min-h-screen bg-background px-4 py-8 font-sans sm:py-14">
  <div class="mx-auto grid w-full max-w-lg gap-6">
    <a href={resolve('/preferences')} class="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
      <ArrowLeft class="size-3.5" /> Settings
    </a>
    <div class="flex flex-wrap items-center gap-3">
      <img src={`${base}/images/logo-only2.png`} alt="" class="size-9 object-contain" aria-hidden="true" />
      <h1 class="brand-text-gradient text-2xl font-semibold">Set up this device</h1>
    </div>

    <ResourceView resource={setup} quiet errorTitle="Hiro didn't answer">
      {#snippet children(https)}
        {#if https.on}{@render steps(https.address)}{:else}
          <Notice tone="info" message="Https is off, so there is nothing to set up. The owner can turn it on in Settings." />
        {/if}
      {/snippet}
    </ResourceView>
  </div>
</main>

{#snippet steps(address: string)}
  <div class="grid gap-6">
    <Segmented options={DEVICES} value={device} onchange={pick} size="sm" label="Device" stretch />

    {#if LIMIT_WARNING[device]}<Notice tone="warning" message={LIMIT_WARNING[device]} />{/if}

    <ol class="grid gap-5 rounded-xl border bg-card p-5 shadow-sm">
      {#each DEVICE_STEPS[device] as step, i (`${device}-${i}`)}
        <li class="flex gap-3">
          <span class="grid size-7 shrink-0 place-items-center rounded-full bg-primary/15 text-sm font-semibold text-primary">{i + 1}</span>
          <div class={['grid min-w-0 flex-1 gap-2 text-sm', step.text && 'pt-1']}>
            {#if step.text}<span>{step.text}</span>{/if}
            {#if step.path}
              <span class="flex flex-wrap items-center gap-x-1 gap-y-1.5">
                {#each step.path as place, at (place)}
                  {#if at > 0}<ChevronRight class="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />{/if}
                  <span class="rounded-md border bg-muted/50 px-2 py-0.5 text-xs font-medium">{place}</span>
                {/each}
              </span>
            {/if}
            {#if step.download}
              <!-- A file, not a page: the browser fetches it itself -->
              <Button class="w-fit" href={CERTIFICATE_URL} data-sveltekit-reload>
                <Download size={15} /> Download certificate
              </Button>
            {/if}
          </div>
        </li>
      {/each}
    </ol>

    {#if opens}
      <Notice tone="success" title="This device is set up">
        {#snippet actions()}<Button size="sm" href={address}>Open {address}</Button>{/snippet}
      </Notice>
    {:else}
      {#if opens === false}<Notice tone="warning" message="This device can't open {address} yet. Go through the steps again." />{/if}
      <Button size="lg" variant="outline" disabled={checking.busy} onclick={() => check(address)}>
        <ShieldCheck size={16} /> {checking.busy ? 'Checking…' : 'Check this device'}
      </Button>
    {/if}
  </div>
{/snippet}
