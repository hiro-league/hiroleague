<script lang="ts">
  // mockup: one setting that is switched on or off, with its options under it only while it is on (a reminder's date,
  // time, deadline, early alerts, repeat): its name, a help tip when it needs one, what it is set to, and the switch.
  //
  // Built from: shadcn-svelte's Switch and the UI kit's HelpTip. New: the block (closest: the kit's PanelRow, a name and
  // a switch with no options under it).
  import type { Snippet } from 'svelte';
  import { Switch } from '$kit/components/ui/switch/index.js';
  import HelpTip from '$kit/ui/help-tip.svelte';

  interface Props {
    label: string;
    help?: string;
    /** What it is set to, beside the name. */
    summary?: string;
    on: boolean;
    onswitch: (on: boolean) => void;
    disabled?: boolean;
    /** Why it is off and cannot be switched on now. */
    off?: string;
    children?: Snippet;
  }
  let { label, help, summary, on, onswitch, disabled = false, off, children }: Props = $props();
</script>

<div class="grid min-w-0 gap-3 rounded-md border px-3 py-2.5">
  <div class="flex items-center gap-3">
    <div class="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-0.5">
      <span class="text-sm font-medium">{label}</span>
      {#if help}<HelpTip {label} text={help} />{/if}
      {#if summary}<span class="text-xs text-muted-foreground">{summary}</span>{/if}
      {#if disabled && off}<span class="text-xs text-muted-foreground">{off}</span>{/if}
    </div>
    <Switch checked={on} {disabled} onCheckedChange={onswitch} aria-label={label} />
  </div>
  {#if on && children}
    <!-- a narrow panel (a phone) scrolls the options sideways rather than pushing the panel wider -->
    <div class="grid min-w-0 gap-3 overflow-x-auto pb-0.5">{@render children()}</div>
  {/if}
</div>
