<script lang="ts">
  import { tick } from 'svelte';
  import { ArrowDown, ArrowLeft, MessageCircle, MessagesSquare } from '@lucide/svelte';
  import { faceReplay } from '$lib/features/chat-channels/face/face-replay.svelte';
  import ChatMessageBubble from '$lib/features/chat-channels/messages/ChatMessageBubble.svelte';
  // Hiro Row 1 - Mind A: how a message Hiro started is marked.
  import ChatMessageComposer from '$lib/features/chat-channels/messages/ChatMessageComposer.svelte';
  import TypingBubble from '$lib/features/chat-channels/messages/TypingBubble.svelte';
  import HiroWarnings from '$lib/features/problems/HiroWarnings.svelte';
  import { can } from '$kit/state/pages';
  import { who } from '$kit/state/who.svelte';
  import { agentMetadataByReplyId } from '$lib/features/chat-channels/messages/agent-message-meta';
  import type { ChatHistoryMessage } from '$lib/api/chat-channels';
  import type { ChatChannelsPageController } from '$lib/features/chat-channels/state/chat-channels-controller.svelte';
  import Avatar from '$kit/ui/avatar.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import Loading from '$kit/ui/loading.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { cn } from '$lib/utils';

  const SCROLL_BOTTOM_THRESHOLD_PX = 32;

  type Props = {
    /** The shared chat engine (same `getChatEngine()` singleton both surfaces bind). */
    ctrl: ChatChannelsPageController;
    /** The floating window: no frame of its own (the window is one), no pictures beside the messages. */
    dense?: boolean;
    class?: string;
  };

  let { ctrl, dense = false, class: cls = '' }: Props = $props();

  // Read-only projections of the controller surface onto the template.
  const channels = $derived(ctrl.channels);
  const channelsLoading = $derived(ctrl.channelsLoading);
  const channelsError = $derived(ctrl.channelsError);
  const messages = $derived(ctrl.messages);
  const messagesLoading = $derived(ctrl.messagesLoading);
  const messagesError = $derived(ctrl.messagesError);
  const liveUpdatesPaused = $derived(ctrl.liveUpdatesPaused);
  const agentTyping = $derived(ctrl.agentTyping);
  /** What is still being made of a message: Hiro's voice for it, or the words of a person's voice message. */
  const makingOf = (m: ChatHistoryMessage) =>
    ctrl.agentVoiceGeneratingMessageId === m.id ? 'voice' : ctrl.beingTranscribed(m) ? 'words' : null;

  let messagesScroller = $state<HTMLDivElement | null>(null);
  let isPinnedToBottom = $state(true);
  let hasUnreadMessages = $state(false);
  let previousSelectedChannelId: string | null = null;
  let previousMessageCount = 0;
  let previousAgentTyping = false;

  function scrollerIsAtBottom(): boolean {
    if (!messagesScroller) return true;
    return (
      messagesScroller.scrollHeight - messagesScroller.scrollTop - messagesScroller.clientHeight <=
      SCROLL_BOTTOM_THRESHOLD_PX
    );
  }

  async function scrollMessagesToBottom(behavior: ScrollBehavior = 'auto') {
    await tick();
    if (!messagesScroller) return;
    messagesScroller.scrollTo({ top: messagesScroller.scrollHeight, behavior });
    isPinnedToBottom = true;
    hasUnreadMessages = false;
  }

  function handleMessagesScroll() {
    isPinnedToBottom = scrollerIsAtBottom();
    if (isPinnedToBottom) {
      hasUnreadMessages = false;
    }
  }

  $effect(() => {
    const channelChanged = ctrl.selectedChannelId !== previousSelectedChannelId;
    const countIncreased = !channelChanged && messages.length > previousMessageCount;
    const typingStarted = agentTyping && !previousAgentTyping;
    const firstLoad = messages.length > 0 && (channelChanged || previousMessageCount === 0);
    const shouldStickToBottom = firstLoad || isPinnedToBottom;

    previousSelectedChannelId = ctrl.selectedChannelId;
    previousMessageCount = messages.length;
    previousAgentTyping = agentTyping;

    if (messages.length === 0) {
      isPinnedToBottom = true;
      hasUnreadMessages = false;
      return;
    }

    if (shouldStickToBottom && (messages.length > 0 || typingStarted)) {
      void scrollMessagesToBottom();
      return;
    }
    if (countIncreased) {
      hasUnreadMessages = true;
    }
  });

  // The box's height is set after the messages are drawn (the page fills the window), and it changes with the
  // window or the panel beside it: a conversation read at its bottom stays at its bottom. The messages themselves grow too,
  // when a card joins one that is already shown.
  $effect(() => {
    const el = messagesScroller;
    if (!el) return;
    const keep = new ResizeObserver(() => {
      if (isPinnedToBottom) el.scrollTop = el.scrollHeight;
    });
    keep.observe(el);
    if (el.firstElementChild) keep.observe(el.firstElementChild);
    return () => keep.disconnect();
  });

  // Only Hiro has a face to show a message again on
  const canReplay = $derived(ctrl.selectedCharacterId === 'hiro');

  // Who wrote it, beside the message. The floating window has no room for it, and its title bar has Hiro's.
  const picturesShown = $derived(!dense);
  // mockup: a person has no photo in the core yet, so their initials stand in for it
  const pictureOf = (m: ChatHistoryMessage) =>
    m.sender_type === 'user'
      ? { name: ctrl.selectedPersonName || 'Someone', src: ctrl.selectedPersonPhoto }
      : { name: 'Hiro', src: ctrl.messagesHeaderPhotoSrc };

  const inboundAgentMetaByReplyId = $derived.by(() => agentMetadataByReplyId(messages));
</script>

<section
  class={cn(
    'flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-hidden p-2',
    !dense && 'rounded-lg border bg-card shadow-sm sm:p-3',
    cls
  )}
>
  <div class="flex min-h-0 flex-1 flex-col gap-2 overflow-hidden">
    {#if ctrl.someoneElses}
      <div class="flex shrink-0 items-center gap-2 border-b pb-2">
        <Button variant="ghost" size="sm" onclick={() => void ctrl.openOwnChat()}><ArrowLeft /> My chat</Button>
        <span class="ml-auto flex min-w-0 items-center gap-2 text-sm font-semibold">
          <span class="truncate">{ctrl.selectedPersonName || 'Someone'}'s chat</span>
          <Avatar name={ctrl.selectedPersonName || 'Someone'} src={ctrl.selectedPersonPhoto} class="size-7 text-xs" />
        </span>
      </div>
    {/if}
    {#if channelsLoading}
      <Loading label="Loading chats…" class="shrink-0" />
    {:else if channelsError}
      <Notice class="shrink-0" title="Could not load chats" message={channelsError} />
    {:else if channels.length === 0}
      <EmptyState
        message="No chats yet."
        hint="A person's chat appears here once they write to Hiro."
        class="shrink-0"
      >
        {#snippet icon()}<MessagesSquare size={22} />{/snippet}
      </EmptyState>
    {:else if messagesLoading}
      <Loading label="Loading messages…" class="shrink-0" />
    {:else if messagesError}
      <Notice class="shrink-0" title="Could not load messages" message={messagesError} />
    {:else}
      <div class="flex min-h-0 min-w-0 flex-1 flex-col gap-3 overflow-hidden">
        {#if liveUpdatesPaused}
          <Notice tone="warning" message="Live updates paused - retrying" class="shrink-0" />
        {/if}
        {#if can(who.me, 'extensions')}<HiroWarnings {dense} />{/if}
        {#if messages.length === 0}
          <div class="flex min-h-0 min-w-0 flex-1 items-center justify-center">
            <EmptyState
              message="No messages in this chat yet."
              hint={ctrl.someoneElses ? undefined : 'Send a message below to get started.'}
              class="w-full max-w-sm"
            >
              {#snippet icon()}<MessageCircle size={22} />{/snippet}
            </EmptyState>
          </div>
        {:else}
          <div class="relative min-h-0 min-w-0 flex-1">
            <div
              bind:this={messagesScroller}
              class={cn('h-full min-h-0 min-w-0 overflow-y-auto', !dense && 'sm:px-1')}
              onscroll={handleMessagesScroll}
            >
              <div class="grid gap-3">
                {#each messages as message, i (message.id)}
                  <ChatMessageBubble
                    {message}
                    {messages}
                    picture={picturesShown ? pictureOf(message) : null}
                    pictureDrawn={messages[i - 1]?.sender_type !== message.sender_type}
                    {inboundAgentMetaByReplyId}
                    selectedChannelId={ctrl.selectedChannelId}
                    making={makingOf(message)}
                    onreplay={canReplay && message.sender_type !== 'user' ? () => faceReplay.toggle(message.id) : undefined}
                    replaying={faceReplay.playing === message.id}
                    showAgentTokensUi={ctrl.showAgentTokensUi}
                    showAgentToolsUi={ctrl.showAgentToolsUi}
                    showFeelingsUi={ctrl.showFeelingsUi}
                  />
                {/each}
                {#if agentTyping}
                  <div class="flex items-start gap-2">
                    {#if picturesShown}
                      <Avatar name="Hiro" src={ctrl.messagesHeaderPhotoSrc} class="hidden size-12 text-base sm:flex" />
                    {/if}
                    <TypingBubble tryingAgain={ctrl.agentTryingAgain} />
                  </div>
                {/if}
              </div>
            </div>
            {#if hasUnreadMessages}
              <Button
                size="sm"
                variant="secondary"
                class="absolute bottom-3 left-1/2 z-10 -translate-x-1/2 shadow-lg"
                onclick={() => void scrollMessagesToBottom('smooth')}
              >
                <ArrowDown size={14} /> New unread Messages
              </Button>
            {/if}
          </div>
        {/if}
      </div>
      <!-- Permissions phase 2: writing to Hiro from the admin stays the owner's until a turn is its writer's (phase 3) -->
      {#if ctrl.selectedChannelId && channels.length > 0 && !channelsError && who.me?.owner && !ctrl.someoneElses}
        <ChatMessageComposer {ctrl} />
      {/if}
    {/if}
  </div>
</section>
