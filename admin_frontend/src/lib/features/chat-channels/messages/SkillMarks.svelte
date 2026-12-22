<script lang="ts">
  // The skills Hiro took up or left while writing a message, on top of its bubble, one line each in the way of "Started
  // by Hiro" (Hiro Harness - What Hiro has in mind, phase 1). For a skill it left: why, then where it stopped.
  import { Sparkles } from '@lucide/svelte';
  import type { SkillMark } from './skill-marks';

  let { marks }: { marks: SkillMark[] } = $props();
</script>

{#each marks as m, i (i)}
  <div class="grid gap-0.5 text-xs">
    <div class="flex flex-wrap items-center gap-1.5">
      <Sparkles class="size-3.5 text-primary" aria-hidden="true" />
      <span class="font-medium text-primary">{m.did === 'took_up' ? 'Took up' : 'Left'} {m.skill}</span>
      {#if m.why}<span class="text-muted-foreground">· {m.why}</span>{/if}
    </div>
    {#if m.where}<p class="pl-5 text-muted-foreground">Stopped at: {m.where}</p>{/if}
  </div>
{/each}
