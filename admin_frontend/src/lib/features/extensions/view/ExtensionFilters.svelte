<script lang="ts">
  // The one list's filters: its kind (one at a time), and only the apps that wait for the owner's approval, on or off
  // beside it. The two combine.
  import { ShieldCheck } from '@lucide/svelte';
  import { Toggle } from '$kit/components/ui/toggle/index.js';
  import FilterBar from '$kit/ui/filter-bar.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import type { ExtensionsController } from '../state/extensions-controller.svelte';

  let { ctrl }: { ctrl: ExtensionsController } = $props();

  const kinds = $derived([
    { value: 'all' as const, label: 'All', count: ctrl.counts.channel + ctrl.counts.app },
    { value: 'channel' as const, label: 'Channels', count: ctrl.counts.channel },
    { value: 'app' as const, label: 'Apps', count: ctrl.counts.app }
  ]);
</script>

<FilterBar class="items-center gap-2">
  <Segmented options={kinds} value={ctrl.kind} onchange={ctrl.setKind} label="Kind shown" />
  <Toggle
    variant="outline"
    size="sm"
    bind:pressed={() => ctrl.attention, ctrl.setAttention}
    class="font-normal text-muted-foreground data-[state=on]:border-primary data-[state=on]:bg-primary/10 data-[state=on]:font-medium data-[state=on]:text-foreground"
  >
    <ShieldCheck /> Needs approval
    <span class={['tabular-nums', ctrl.waitingCount ? 'font-medium text-primary' : 'text-muted-foreground']}>{ctrl.waitingCount}</span>
  </Toggle>
</FilterBar>
