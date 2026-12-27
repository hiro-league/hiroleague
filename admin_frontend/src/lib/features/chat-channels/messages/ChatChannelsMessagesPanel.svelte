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
  import { quotedBy } from '$lib/features/chat-channels/messages/message-quote';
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
    // One just sent here is gone to, though a reply is often written from further up, beside what it answers
    const justSent = countIncreased && (messages.at(-1)?.message_pk ?? 0) < 0;
    const shouldStickToBottom = firstLoad || isPinnedToBottom || justSent;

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

  // Permissions phase 2: writing to Hiro from the admin stays the owner's until a turn is its writer's (phase 3). Replying
  // and giving an emoji go with it.
  const canWrite = $derived(!!ctrl.selectedChannelId && !!who.me?.owner && !ctrl.someoneElses);
  const personName = $derived(ctrl.someoneElses ? ctrl.selectedPersonName || 'Someone' : 'You');

  let composer = $state<ReturnType<typeof ChatMessageComposer> | null>(null);
  /** The message whose actions a press on a touch screen shows. */
  let touched = $state<string | null>(null);
  /** The message just reached from a reply to it, marked for a moment. */
  let found = $state<string | null>(null);
  let foundTimer: ReturnType<typeof setTimeout> | undefined;
  const FOUND_MS = 1800;

  const shownIds = $derived(new Set(messages.map((m) => m.id)));

  function reply(message: ChatHistoryMessage) {
    touched = null;
    ctrl.replyTo(message);
    composer?.focusBox();
  }

  function giveEmoji(message: ChatHistoryMessage, emoji: string) {
    touched = null;
    ctrl.pressEmoji(message, emoji);
  }

  function goTo(id: string) {
    const box = messagesScroller;
    const row = box?.querySelector<HTMLElement>(`[data-message="${CSS.escape(id)}"]`);
    if (!box || !row) return;
    // The box alone scrolls, never the page around it
    const from = row.getBoundingClientRect().top - box.getBoundingClientRect().top;
    box.scrollTo({ top: box.scrollTop + from - Math.max(24, (box.clientHeight - row.clientHeight) / 2), behavior: 'smooth' });
    found = id;
    clearTimeout(foundTimer);
    foundTimer = setTimeout(() => (found = null), FOUND_MS);
  }

  /** A press beside the message whose actions show puts them away. */
  function pressedElsewhere(el: HTMLElement) {
    const down = (e: PointerEvent) => {
      if (touched && !(e.target as Element).closest(`[data-message="${CSS.escape(touched)}"]`)) touched = null;
    };
    el.addEventListener('pointerdown', down);
    return () => el.removeEventListener('pointerdown', down);
  }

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
              {@attach pressedElsewhere}
            >
              <!-- The room at the top is for the first message's actions -->
              <div class={cn('grid gap-3', canWrite && 'pt-6')}>
                {#each messages as message, i (message.id)}
                  {@const quote = quotedBy(message)}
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
                    person={personName}
                    emojis={ctrl.emojisOf(message)}
                    onreply={canWrite ? () => reply(message) : undefined}
                    onemoji={canWrite ? (emoji) => giveEmoji(message, emoji) : undefined}
                    actionsShown={touched === message.id}
                    ontouch={canWrite ? () => (touched = touched === message.id ? null : message.id) : undefined}
                    onquote={quote && shownIds.has(quote.id) ? () => goTo(quote.id) : undefined}
                    found={found === message.id}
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
            {#if !isPinnedToBottom}
              <Button
                size={hasUnreadMessages ? 'sm' : 'icon'}
                variant="secondary"
                class="absolute bottom-3 left-1/2 z-10 -translate-x-1/2 rounded-full border shadow-lg"
                aria-label={hasUnreadMessages ? undefined : 'Go to the last message'}
                title={hasUnreadMessages ? undefined : 'Go to the last message'}
                onclick={() => void scrollMessagesToBottom('smooth')}
              >
                <ArrowDown size={16} />{#if hasUnreadMessages}New unread Messages{/if}
              </Button>
            {/if}
          </div>
        {/if}
      </div>
      {#if canWrite}
        <ChatMessageComposer {ctrl} bind:this={composer} />
      {/if}
    {/if}
  </div>
</section>
