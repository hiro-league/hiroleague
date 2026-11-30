<script lang="ts">
  // The wizard's steps across its top: done, the one it is at, and those to come. The lights are the upgrade
  // dialog's (StatusDot: ok, info, off), laid side by side.
  import StatusDot from '$kit/ui/status-dot.svelte';

  let { steps, at }: { steps: { id: string; label: string }[]; at: number } = $props();
</script>

<ol class="flex flex-wrap items-center justify-center gap-x-3 gap-y-1 font-sans text-xs">
  {#each steps as step, i (step.id)}
    {#if i > 0}<li aria-hidden="true" class="h-px w-4 bg-border"></li>{/if}
    <li class="flex items-center gap-1.5" aria-current={i === at ? 'step' : undefined}>
      <StatusDot tone={i < at ? 'ok' : i === at ? 'info' : 'off'} label={i < at ? 'Done' : i === at ? 'Now' : 'To come'} />
      <span class={i === at ? 'font-medium text-foreground' : 'text-muted-foreground'}>{step.label}</span>
    </li>
  {/each}
</ol>
