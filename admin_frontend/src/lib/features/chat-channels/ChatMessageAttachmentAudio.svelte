<script lang="ts">
  // A message's voice, beside its bubble: a small play button with its length. Pressed, it plays and opens into a wider
  // player with a slider and the speed (one is open at a time). The sound is the admin's one player's, so Hiro's window
  // shows and controls the same one, and it goes on when this message leaves the page.
  // Built from: shadcn's Button and Slider; the player around them is new (the browser's own can't be this small).
  import { LoaderCircle, Pause, Play, VolumeX } from '@lucide/svelte';
  import { errorMessage } from '$kit/api/client';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Slider } from '$kit/components/ui/slider/index.js';
  import { openVoicePlayer } from '$lib/features/chat-channels/chat-audio-coordinator';
  import PlaybackSpeedButton from '$lib/features/chat-channels/messages/PlaybackSpeedButton.svelte';
  import { playerShift } from '$lib/features/chat-channels/shared/player-place';
  import { recordedLabel } from '$lib/features/chat-channels/shared/recording-clock';
  import { voicePlayer } from '$lib/features/chat-channels/voice-player.svelte';
  import type { ChatMessageContentItem } from '$lib/api/chat-channels';

  type Props = {
    channelId: number;
    externalMessageId: string;
    audioItem: ChatMessageContentItem;
    /** Hiro's own message: its face says it. */
    hiro: boolean;
    /** The side the open player grows to: the one the message isn't on. */
    grows: 'left' | 'right';
  };

  let { channelId, externalMessageId, audioItem, hiro, grows }: Props = $props();
  const uid = $props.id();

  /** The open player's width (px). */
  const WIDTH = 288;

  let problem = $state<string | null>(null);
  let box = $state<HTMLDivElement | null>(null);
  let shift = $state(0);

  const open = $derived($openVoicePlayer === uid);
  /** One just recorded here is played from the page's own copy. */
  const ownCopy = $derived.by(() => {
    const made = audioItem.metadata?.optimistic_audio_url;
    return typeof made === 'string' && made ? made : null;
  });
  /** This message's voice is the one in the player, whoever started it. */
  const mine = $derived(voicePlayer.clip?.messageId === externalMessageId);
  const loading = $derived(voicePlayer.loading === externalMessageId);
  const playing = $derived(mine && voicePlayer.playing);
  const at = $derived(mine ? voicePlayer.at : 0);
  /** In seconds. */
  const length = $derived((mine && voicePlayer.length) || (Number(audioItem.metadata?.duration_ms) || 0) / 1000);

  $effect(() => {
    void externalMessageId;
    const url = ownCopy;
    return () => {
      if (url) voicePlayer.release(url);
      problem = null;
    };
  });

  async function play() {
    openVoicePlayer.set(uid);
    if (mine) return voicePlayer.resume();
    try {
      await voicePlayer.play({ channelId, messageId: externalMessageId, audio: audioItem, hiro });
    } catch (e) {
      problem = errorMessage(e);
      close();
    }
  }

  const press = () => (playing ? voicePlayer.pause() : void play());

  function close() {
    if (open) openVoicePlayer.set(null);
  }

  /** The open player keeps its place in the row as the window changes, and a click elsewhere puts one that isn't
   *  playing back to its small button, which goes on from the same place. */
  function opened(node: HTMLElement) {
    const row = box?.parentElement;
    const keep = new ResizeObserver(() => {
      if (box && row) shift = playerShift(box.getBoundingClientRect(), row.getBoundingClientRect(), WIDTH, grows);
    });
    if (row) keep.observe(row);
    const onDown = (e: PointerEvent) => {
      if (!playing && !node.contains(e.target as Node)) close();
    };
    document.addEventListener('pointerdown', onDown);
    return () => {
      keep.disconnect();
      document.removeEventListener('pointerdown', onDown);
    };
  }
</script>

<div bind:this={box} class="relative shrink-0 self-center font-sans">
  <Button
    variant="outline"
    size="sm"
    class={['rounded-full pr-2.5 pl-2 text-xs tabular-nums', open && 'invisible']}
    disabled={!!problem || loading}
    aria-label={problem ? 'This voice message is not available' : playing ? 'Pause the voice message' : 'Play the voice message'}
    onclick={press}
  >
    {#if problem}<VolumeX size={14} />{:else if loading}<LoaderCircle size={14} class="animate-spin" />{:else if playing}<Pause size={14} fill="currentColor" />{:else}<Play size={14} fill="currentColor" />{/if}
    {length ? recordedLabel((mine && !voicePlayer.ended ? at : length) * 1000) : ''}
  </Button>
  {#if open}
    <div
      class="absolute top-1/2 z-10 flex max-w-[80vw] -translate-y-1/2 items-center gap-2 rounded-full border bg-popover py-1 pr-1.5 pl-1 text-popover-foreground shadow-md"
      style:width="{WIDTH}px"
      style:left="{shift}px"
      role="group"
      aria-label="Voice message"
      {@attach opened}
    >
      <Button
        size="icon"
        class="rounded-full"
        aria-label={playing ? 'Pause' : 'Play'}
        title={playing ? 'Pause' : 'Play'}
        disabled={loading}
        onclick={press}
      >
        {#if loading}<LoaderCircle size={15} class="animate-spin" />{:else if playing}<Pause size={15} fill="currentColor" />{:else}<Play size={15} fill="currentColor" />{/if}
      </Button>
      <!-- In tenths of a second, so the slider's steps are whole numbers -->
      <Slider
        type="single"
        min={0}
        max={Math.max(1, Math.ceil(length * 10))}
        step={1}
        value={Math.min(Math.round(at * 10), Math.ceil(length * 10))}
        onValueChange={(v: number) => mine && voicePlayer.seek(v / 10)}
        class="min-w-0 flex-1"
        aria-label="Place in the voice message"
      />
      <span class="shrink-0 text-[11px] text-muted-foreground tabular-nums">
        {recordedLabel(at * 1000)} / {recordedLabel(length * 1000)}
      </span>
      <PlaybackSpeedButton class="rounded-full" />
    </div>
  {/if}
</div>
