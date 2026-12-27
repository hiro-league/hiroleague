<script lang="ts">
  // A message's voice, beside its bubble: a small play button with its length. Pressed, it plays and opens into a wider
  // player with a slider and the speed (one is open at a time). The sound is fetched at the first press.
  // Built from: shadcn's Button and Slider; the player around them is new (the browser's own can't be this small).
  import { tick } from 'svelte';
  import { LoaderCircle, Pause, Play, VolumeX } from '@lucide/svelte';
  import { errorMessage } from '$kit/api/client';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Slider } from '$kit/components/ui/slider/index.js';
  import {
    chatAudioPlaybackRate,
    openVoicePlayer,
    takeoverChatAudioPlayback,
    releaseChatAudioPlayback
  } from '$lib/features/chat-channels/chat-audio-coordinator';
  import PlaybackSpeedButton from '$lib/features/chat-channels/messages/PlaybackSpeedButton.svelte';
  import { playerShift } from '$lib/features/chat-channels/shared/player-place';
  import { recordedLabel } from '$lib/features/chat-channels/shared/recording-clock';
  import { fetchChatMessageAttachmentBlob, parseMessageAttachmentSlot } from '$lib/api/chat-channels';
  import type { ChatMessageContentItem } from '$lib/api/chat-channels';

  type Props = {
    channelId: number;
    externalMessageId: string;
    audioItem: ChatMessageContentItem;
    /** The side the open player grows to: the one the message isn't on. */
    grows: 'left' | 'right';
  };

  let { channelId, externalMessageId, audioItem, grows }: Props = $props();
  const uid = $props.id();

  /** The open player's width (px). */
  const WIDTH = 288;

  let url = $state<string | null>(null);
  let problem = $state<string | null>(null);
  let loading = $state(false);
  let audioEl = $state<HTMLAudioElement | null>(null);
  let at = $state(0);
  let duration = $state(NaN);
  let paused = $state(true);
  let box = $state<HTMLDivElement | null>(null);
  let shift = $state(0);

  const open = $derived($openVoicePlayer === uid);
  /** One just recorded here is played from the page's own copy. */
  const ownCopy = $derived.by(() => {
    const made = audioItem.metadata?.optimistic_audio_url;
    return typeof made === 'string' && made ? made : null;
  });
  const keptMs = $derived(Number(audioItem.metadata?.duration_ms) || 0);
  /** In seconds. A recording made in the browser doesn't know its own length: the message does. */
  const length = $derived(Number.isFinite(duration) && duration > 0 ? duration : keptMs / 1000);

  $effect(() => {
    void externalMessageId;
    url = ownCopy;
    return () => {
      if (url) URL.revokeObjectURL(url);
      url = null;
      problem = null;
      at = 0;
    };
  });

  $effect(() => {
    const el = audioEl;
    return () => {
      if (el) releaseChatAudioPlayback(el);
    };
  });

  $effect(() => {
    if (!audioEl) return;
    audioEl.defaultPlaybackRate = audioEl.playbackRate = $chatAudioPlaybackRate;
  });

  async function load(): Promise<boolean> {
    if (url) return true;
    const id = externalMessageId;
    loading = true;
    try {
      const blob = await fetchChatMessageAttachmentBlob(channelId, id, parseMessageAttachmentSlot(audioItem.body) ?? 0);
      if (id !== externalMessageId || !box) return false; // its message left the page meanwhile
      url = URL.createObjectURL(blob);
      return true;
    } catch (e) {
      problem = errorMessage(e);
      return false;
    } finally {
      loading = false;
    }
  }

  async function play() {
    if (loading || !(await load())) return;
    openVoicePlayer.set(uid);
    await tick();
    try {
      await audioEl?.play();
    } catch (e) {
      // A pause before it began is no problem
      if (e instanceof DOMException && e.name === 'AbortError') return;
      problem = errorMessage(e);
      close();
    }
  }

  function close() {
    audioEl?.pause();
    if (open) openVoicePlayer.set(null);
  }

  /** The open player keeps its place in the row as the window changes, and a click elsewhere puts one that isn't
   *  playing back to its small button. */
  function opened(node: HTMLElement) {
    const row = box?.parentElement;
    const keep = new ResizeObserver(() => {
      if (box && row) shift = playerShift(box.getBoundingClientRect(), row.getBoundingClientRect(), WIDTH, grows);
    });
    if (row) keep.observe(row);
    const onDown = (e: PointerEvent) => {
      if (paused && !node.contains(e.target as Node)) close();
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
    disabled={!!problem}
    aria-label={problem ? 'This voice message is not available' : 'Play the voice message'}
    onclick={() => void play()}
  >
    {#if problem}<VolumeX size={14} />{:else if loading}<LoaderCircle size={14} class="animate-spin" />{:else}<Play size={14} fill="currentColor" />{/if}
    {length ? recordedLabel(length * 1000) : ''}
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
        aria-label={paused ? 'Play' : 'Pause'}
        title={paused ? 'Play' : 'Pause'}
        onclick={() => (paused ? void play() : audioEl?.pause())}
      >
        {#if paused}<Play size={15} fill="currentColor" />{:else}<Pause size={15} fill="currentColor" />{/if}
      </Button>
      <!-- In tenths of a second, so the slider's steps are whole numbers -->
      <Slider
        type="single"
        min={0}
        max={Math.max(1, Math.ceil(length * 10))}
        step={1}
        value={Math.min(Math.round(at * 10), Math.ceil(length * 10))}
        onValueChange={(v: number) => (at = v / 10)}
        class="min-w-0 flex-1"
        aria-label="Place in the voice message"
      />
      <span class="shrink-0 text-[11px] text-muted-foreground tabular-nums">
        {recordedLabel(at * 1000)} / {recordedLabel(length * 1000)}
      </span>
      <PlaybackSpeedButton class="rounded-full" />
    </div>
  {/if}
  {#if url}
    <audio
      bind:this={audioEl}
      src={url}
      preload="metadata"
      bind:currentTime={at}
      bind:duration
      bind:paused
      onplay={() => audioEl && takeoverChatAudioPlayback(audioEl, externalMessageId)}
      onpause={() => audioEl && releaseChatAudioPlayback(audioEl)}
    ></audio>
  {/if}
</div>
