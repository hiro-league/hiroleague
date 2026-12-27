<script lang="ts">
  // The message box, as WhatsApp has it: the emojis at its left, and one button at its right end, the microphone while
  // the box is empty and Send once there are words. The options that go with a message are the options panel's.
  import { tick } from 'svelte';
  import { Mic, SendHorizontal, X } from '@lucide/svelte';
  import { resolve } from '$app/paths';
  import { Button } from '$kit/components/ui/button/index.js';
  import { slide } from 'svelte/transition';
  import EmojiButton from '$lib/features/chat-channels/messages/EmojiButton.svelte';
  import MessageQuote from '$lib/features/chat-channels/messages/MessageQuote.svelte';
  import VoiceRecordingBar from '$lib/features/chat-channels/messages/VoiceRecordingBar.svelte';
  import type { ChatChannelsPageController } from '$lib/features/chat-channels/state/chat-channels-controller.svelte';
  import { serverReadiness } from '$lib/runtime/server-readiness.svelte';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import Notice from '$kit/ui/notice.svelte';

  type Props = { ctrl: ChatChannelsPageController };
  let { ctrl }: Props = $props();

  let draftTextareaEl = $state<HTMLTextAreaElement | null>(null);
  let focusedReadyChannelId: string | null = null;

  async function focusDraftTextarea() {
    await tick();
    draftTextareaEl?.focus();
  }

  /** For the conversation above: Reply on a message goes on in the box. */
  export function focusBox() {
    void focusDraftTextarea();
  }

  /** Escape lets go of the message being replied to, from anywhere in the message box. */
  function escapes(el: HTMLElement) {
    const down = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || !ctrl.replyingTo) return;
      ctrl.cancelReply();
      focusBox();
    };
    el.addEventListener('keydown', down);
    return () => el.removeEventListener('keydown', down);
  }

  // Focus the draft box once a channel's messages are ready (not while loading/recording).
  $effect(() => {
    if (
      !ctrl.selectedChannelId ||
      ctrl.messagesLoading ||
      ctrl.composingBusy ||
      ctrl.recordingStartedAt !== null ||
      focusedReadyChannelId === ctrl.selectedChannelId
    ) {
      return;
    }
    focusedReadyChannelId = ctrl.selectedChannelId;
    void focusDraftTextarea();
  });

  async function submitDraftAndRefocus() {
    await ctrl.submitDraftText();
    await focusDraftTextarea();
  }

  async function finalizeRecordingAndRefocus() {
    await ctrl.finalizeRecording();
    await focusDraftTextarea();
  }

  /** Where the cursor is, over what is selected; the picker stays open for the next one. */
  async function insertEmoji(emoji: string) {
    const text = ctrl.draftMessage;
    const from = draftTextareaEl?.selectionStart ?? text.length;
    const to = draftTextareaEl?.selectionEnd ?? text.length;
    ctrl.draftMessage = text.slice(0, from) + emoji + text.slice(to);
    await tick();
    draftTextareaEl?.setSelectionRange(from + emoji.length, from + emoji.length);
  }

  const recording = $derived(ctrl.recordingStartedAt !== null);
  const hasWords = $derived(ctrl.draftMessage.trim() !== '');
</script>

<div class="shrink-0 space-y-2 font-sans text-sm" {@attach escapes}>
  {#if ctrl.micRefused}
    {@const refused = ctrl.micRefused}
    {#snippet setUp()}<Button size="sm" variant="outline" href={resolve('/set-up-device')}>Set up this device</Button>{/snippet}
    <Notice tone="warning" message={refused.message} actions={refused.setUp ? setUp : undefined} />
  {/if}
  {#if ctrl.replyingTo}
    <div class="flex items-center gap-1" role="group" aria-label="Replying to" transition:slide={{ duration: 120 }}>
      <MessageQuote quote={ctrl.replyingTo} person="You" class="flex-1" />
      <Button
        variant="ghost"
        size="icon-sm"
        class="shrink-0 rounded-full"
        aria-label="Cancel the reply"
        title="Cancel the reply"
        onclick={() => {
          ctrl.cancelReply();
          focusBox();
        }}
      >
        <X />
      </Button>
    </div>
  {/if}
  <!-- The message box keeps its place and size while a voice message is recorded over it. -->
  <div class="relative">
    <div
      class={[
        'flex items-end gap-1 rounded-3xl border border-input bg-background p-1.5 transition-colors focus-within:border-ring dark:bg-input/30',
        recording && 'invisible'
      ]}
      inert={recording}
    >
      <EmojiButton onpick={(e) => void insertEmoji(e)} onclose={() => void focusDraftTextarea()} disabled={ctrl.composingBusy} />
      <Textarea
        bind:ref={draftTextareaEl}
        class="max-h-40 min-h-9 min-w-0 flex-1 resize-none rounded-none border-0 bg-transparent px-1 py-2 leading-5 placeholder:text-muted-foreground/60 focus-visible:ring-0 disabled:bg-transparent dark:bg-transparent dark:disabled:bg-transparent"
        placeholder="Ask Hiro Anything"
        rows={1}
        bind:value={ctrl.draftMessage}
        onkeydown={(ev) => {
          if (ev.key !== 'Enter' || (ev.shiftKey && !ev.ctrlKey && !ev.metaKey)) return;
          ev.preventDefault();
          if (serverReadiness.ready) void submitDraftAndRefocus();
        }}
        disabled={ctrl.composingBusy}
      />
      {#if hasWords}
        <Button
          size="icon-lg"
          class="rounded-full bg-success text-background hover:bg-success/90"
          aria-label="Send message"
          title={serverReadiness.ready
            ? 'Send message (Enter)'
            : 'HiroServer is still starting — send will be available momentarily.'}
          disabled={ctrl.composingBusy || !serverReadiness.ready}
          onclick={() => void submitDraftAndRefocus()}
        >
          <SendHorizontal class="size-5" fill="currentColor" />
        </Button>
      {:else}
        <Button
          variant="ghost"
          size="icon-lg"
          class="rounded-full"
          aria-label="Record voice message"
          title="Record voice message"
          disabled={ctrl.composingBusy}
          onclick={() => void ctrl.beginRecording()}
        >
          <Mic class="size-5" />
        </Button>
      {/if}
    </div>
    {#if recording}
      <VoiceRecordingBar {ctrl} onsend={() => void finalizeRecordingAndRefocus()} />
    {/if}
  </div>
</div>
