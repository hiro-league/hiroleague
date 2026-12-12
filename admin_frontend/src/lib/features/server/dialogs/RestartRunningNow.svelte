<script lang="ts">
  // The Restart dialog's list of what the workspace's core runs now, read again every few seconds while the dialog is
  // open, and its buttons (Ground B phase 12): with nothing running, Restart; with work running, Wait and restart (the
  // core finishes it, refusing new long work meanwhile) or Restart now (it is cut).
  //
  // Built from: the UI kit's Resource and Button; Background work's RunningNowList.
  import { Button } from '$kit/components/ui/button/index.js';
  import * as Dialog from '$kit/components/ui/dialog/index.js';
  import { Resource } from '$kit/state/resource.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import { getRunningNow } from '$lib/api/jobs';
  import type { StopMode } from '$lib/api/server';
  import RunningNowList from '$lib/features/background-work/RunningNowList.svelte';

  interface Props {
    workspaceId: string;
    busy: boolean;
    oncancel: () => void;
    onrestart: (mode: StopMode) => void;
  }

  let { workspaceId, busy, oncancel, onrestart }: Props = $props();

  const EVERY = 3_000;
  const running = new Resource((signal) => getRunningNow(workspaceId, signal), { every: EVERY });
  const list = $derived(running.data?.running_now ?? []);
</script>

<div class="grid gap-2">
  <SectionLabel>Running now</SectionLabel>
  {#if running.data}
    <RunningNowList running={list} empty="Nothing running: it restarts at once." />
  {:else if running.error}
    <p class="text-sm text-muted-foreground">What runs couldn't be read.</p>
  {:else}
    <p class="text-sm text-muted-foreground">Reading what runs…</p>
  {/if}
</div>

<Dialog.Footer>
  <Button variant="outline" onclick={oncancel}>Cancel</Button>
  {#if list.length > 0}
    <Button variant="destructive" disabled={busy} onclick={() => onrestart('now')}>Restart now</Button>
    <Button disabled={busy} onclick={() => onrestart('wait')}>Wait and restart</Button>
  {:else}
    <Button disabled={busy} onclick={() => onrestart('wait')}>Restart</Button>
  {/if}
</Dialog.Footer>
