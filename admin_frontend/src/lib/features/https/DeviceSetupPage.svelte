<script lang="ts">
  /**
   * mockup (Https for the house names, phase 1): Set up this device. The steps that make the device in hand trust
   * Hiro's certificate, then a check that it worked. It has no menu and asks for no sign-in: a phone needs it before
   * anyone signed in on it. The first check fails and the next one works, to show both answers.
   */
  import { base, resolve } from '$app/paths';
  import { ArrowLeft, ChevronRight, Download, ShieldCheck } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Action } from '$kit/state/action.svelte';
  import Feedback from '$kit/ui/feedback.svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import { DEVICE_STEPS, DEVICES, LIMIT_WARNING, deviceOf, type DeviceKind } from './device-steps';

  const CHECK_MS = 900;

  let device = $state<DeviceKind>(deviceOf(navigator.userAgent, navigator.maxTouchPoints));
  let checks = $state(0);
  const checking = new Action();
  const downloading = new Action();
  const trusted = $derived(checks > 1);

  const check = () =>
    checking.run(async () => {
      await new Promise((done) => setTimeout(done, CHECK_MS));
      checks += 1;
    });

  function pick(next: DeviceKind) {
    device = next;
    checks = 0;
    downloading.clear();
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
      <MockupBadge />
    </div>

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
              <Button class="w-fit" onclick={() => downloading.run(async () => 'hiro.crt would download here.')}>
                <Download size={15} /> Download certificate
              </Button>
              <Feedback action={downloading} />
            {/if}
          </div>
        </li>
      {/each}
    </ol>

    {#if trusted}
      <Notice tone="success" title="This device is set up">
        {#snippet actions()}<!-- mockup: opens this admin, https://hiro.local in the real build --><Button size="sm" href={resolve('/')}>Open https://hiro.local</Button>{/snippet}
      </Notice>
    {:else}
      {#if checks > 0}<Notice tone="warning" message="This device doesn't trust the certificate yet. Go through the steps again." />{/if}
      <Button size="lg" variant="outline" disabled={checking.busy} onclick={check}>
        <ShieldCheck size={16} /> {checking.busy ? 'Checking…' : 'Check this device'}
      </Button>
    {/if}
  </div>
</main>
