<script lang="ts">
  // A voice message being recorded, in the message box's own place: the controls together at its right end, as WhatsApp
  // has them (discard, the time, the sound, pause, send).
  // Built from: shadcn's Button; the sound wave is new (the kit's AreaChart draws a measure over time, not a live
  // sound).
  import { Mic, Pause, SendHorizontal, Trash2 } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { poll } from '$kit/state/poll.svelte';
  import type { ChatChannelsPageController } from '$lib/features/chat-channels/state/chat-channels-controller.svelte';
  import { recordedLabel } from '$lib/features/chat-channels/shared/recording-clock';
  import { cn } from '$lib/utils';

  type Props = { ctrl: ChatChannelsPageController; onsend: () => void };
  let { ctrl, onsend }: Props = $props();

  const BARS = 32;
  /** The newest sound at the right end, the older ones moving away from it. */
  let wave = $state<number[]>(Array(BARS).fill(0));
  let elapsed = $state(0);

  function measure() {
    elapsed = ctrl.recordedMs();
    if (!ctrl.recordingPaused) wave = [...wave.slice(1), ctrl.recordingLevel()];
  }
  poll(measure, 100);
</script>

<div
  class="absolute inset-0 flex items-center justify-end gap-1 rounded-3xl border border-input bg-background p-1.5 sm:gap-2 dark:bg-input/30"
  role="group"
  aria-label="Recording a voice message"
>
  <Button
    variant="ghost"
    size="icon"
    class="shrink-0 rounded-full"
    title="Discard"
    aria-label="Discard the recording"
    onclick={() => void ctrl.discardRecording()}
  >
    <Trash2 size={18} />
  </Button>
  <span
    class={cn('size-2.5 shrink-0 rounded-full bg-destructive', !ctrl.recordingPaused && 'animate-pulse')}
    role="img"
    aria-label={ctrl.recordingPaused ? 'Paused' : 'Recording'}
  ></span>
  <span class="min-w-10 shrink-0 text-base tabular-nums">{recordedLabel(elapsed)}</span>
  <span class="flex h-7 min-w-0 items-center justify-end gap-[2px] overflow-hidden" aria-hidden="true">
    {#each wave as level, i (i)}
      <span
        class="w-[2px] shrink-0 rounded-full bg-muted-foreground transition-[height] duration-100"
        style:height="{Math.max(10, level * 100)}%"
      ></span>
    {/each}
  </span>
  <Button
    variant="ghost"
    size="icon"
    class="shrink-0 rounded-full text-destructive hover:text-destructive"
    title={ctrl.recordingPaused ? 'Go on recording' : 'Pause'}
    aria-label={ctrl.recordingPaused ? 'Go on recording' : 'Pause the recording'}
    onclick={() => (ctrl.recordingPaused ? ctrl.resumeRecording() : ctrl.pauseRecording())}
  >
    {#if ctrl.recordingPaused}<Mic size={20} />{:else}<Pause size={20} fill="currentColor" />{/if}
  </Button>
  <Button
    size="icon"
    class="size-9 shrink-0 rounded-full bg-success text-background hover:bg-success/90"
    title="Send"
    aria-label="Send the voice message"
    onclick={onsend}
  >
    <SendHorizontal size={20} fill="currentColor" />
  </Button>
</div>
