<script lang="ts">
  import { fly } from 'svelte/transition';
  import { BellRing, RotateCcw, Square } from '@lucide/svelte';
  import {
    historyMessageFirstAudio,
    historyMessageText,
    type AgentMessageMetadata,
    type ChatHistoryMessage,
    type MessageEmojis as Emojis
  } from '$lib/api/chat-channels';
  import ChatMessageAttachmentAudio from '$lib/features/chat-channels/ChatMessageAttachmentAudio.svelte';
  import { formatChatTimestamp } from '$lib/features/chat-channels/chat-datetime';
  import AgentTokenCounter from '$lib/features/chat-channels/messages/AgentTokenCounter.svelte';
  import AgentToolStack from '$lib/features/chat-channels/messages/AgentToolStack.svelte';
  import SkillMarks from '$lib/features/chat-channels/messages/SkillMarks.svelte';
  import { byHiro, endings, skillMarks } from '$lib/features/chat-channels/messages/skill-marks';
  import LinkCard from '$lib/features/chat-channels/messages/LinkCard.svelte';
  import { linkCard } from '$lib/features/chat-channels/messages/link-card';
  import MessageActions from '$lib/features/chat-channels/messages/MessageActions.svelte';
  import MessageEmojis from '$lib/features/chat-channels/messages/MessageEmojis.svelte';
  import MessageInTheMaking from '$lib/features/chat-channels/messages/MessageInTheMaking.svelte';
  import { pressMessage } from '$lib/features/chat-channels/messages/press-message';
  import MessageQuote from '$lib/features/chat-channels/messages/MessageQuote.svelte';
  import { quotedBy } from '$lib/features/chat-channels/messages/message-quote';
  import MessageText from '$lib/features/chat-channels/messages/MessageText.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import Avatar from '$kit/ui/avatar.svelte';
  import FeltLines from '$lib/features/chat-channels/messages/FeltLines.svelte';
  import { feltLines } from '$lib/features/chat-channels/messages/felt-lines';
  import {
    agentCostLabel,
    agentElapsedLabel,
    agentInputTokensIncludingCached,
    agentOutputTokens,
    agentTokensShouldAnimate,
    agentTools,
    resolveAgentMetadata,
    shouldShowAgentTelemetry,
    startedByHiro,
    startedByHiroWords,
    telemetryBreakdownTitle
  } from '$lib/features/chat-channels/messages/agent-message-meta';
  import { cn } from '$lib/utils';
  import { CAT } from '$kit/ui/category';

  type Props = {
    message: ChatHistoryMessage;
    /** All messages in the thread — used to dedupe telemetry across a user/agent pair. */
    messages: ChatHistoryMessage[];
    /** Inbound (user) agent metadata indexed by `reply_id`. */
    inboundAgentMetaByReplyId: Map<string, AgentMessageMetadata>;
    selectedChannelId: string | null;
    /** What is still being made of it: its voice, or its words (a voice message being written down). */
    making?: 'voice' | 'words' | null;
    /** Shows it again on Hiro's face, or stops it; none for a message with nothing to show. */
    onreplay?: () => void;
    replaying?: boolean;
    showAgentTokensUi: boolean;
    showAgentToolsUi: boolean;
    showFeelingsUi: boolean;
    /** Who wrote it, for the picture beside the bubble; null: no pictures here. */
    picture?: { name: string; src: string | null } | null;
    /** Drawn beside the first of several in a row; the others keep its room, so the bubbles stay in line. */
    pictureDrawn?: boolean;
    /** The person's name beside their quote and their emoji. */
    person: string;
    emojis: Emojis;
    /** Reply and React; none in a chat that is only read. */
    onreply?: () => void;
    onemoji?: (emoji: string) => void;
    /** Its actions show without a pointer over it, after a press on a touch screen, which `ontouch` tells. */
    actionsShown?: boolean;
    ontouch?: () => void;
    /** Goes to the message it replies to; none when that one isn't in the conversation shown. */
    onquote?: () => void;
    /** Just reached from a reply to it. */
    found?: boolean;
  };

  let {
    message,
    messages,
    inboundAgentMetaByReplyId,
    selectedChannelId,
    making = null,
    onreplay,
    replaying = false,
    showAgentTokensUi,
    showAgentToolsUi,
    showFeelingsUi,
    picture = null,
    pictureDrawn = true,
    person,
    emojis,
    onreply,
    onemoji,
    actionsShown = false,
    ontouch,
    onquote,
    found = false
  }: Props = $props();

  const isUser = $derived(message.sender_type === 'user');
  const textBody = $derived(historyMessageText(message));
  // A message Hiro started on its own (a due reminder, a check-in): a line on top says so and why
  const started = $derived(isUser ? null : startedByHiro(message));
  // The skills Hiro took up or left while writing it: lines on top, like the one above. The ones that ended by
  // themselves after it (the conversation went quiet, or they were switched off): a line under it, whoever wrote it
  const marks = $derived(skillMarks(message));
  const skills = $derived(byHiro(marks));
  const ended = $derived(endings(marks));
  const card = $derived(linkCard(message));
  const quote = $derived(quotedBy(message));
  const hasEmojis = $derived(!!(emojis.person || emojis.hiro));
  const audioItem = $derived(historyMessageFirstAudio(message));
  const agentMeta = $derived(resolveAgentMetadata(message, isUser, inboundAgentMetaByReplyId));
  const showAgentMeta = $derived(shouldShowAgentTelemetry(message, agentMeta, isUser, messages));
  const outputTokens = $derived(showAgentMeta ? agentOutputTokens(agentMeta) : 0);
  const inputTokensIncl = $derived(showAgentMeta ? agentInputTokensIncludingCached(agentMeta) : 0);
  const toolCalls = $derived(showAgentMeta ? agentTools(agentMeta) : []);
  const tokenCountAnimates = $derived(showAgentMeta && agentTokensShouldAnimate(agentMeta));
  const costLabel = $derived(showAgentMeta ? agentCostLabel(agentMeta) : '');
  const elapsedLabel = $derived(showAgentMeta ? agentElapsedLabel(agentMeta) : '');
  const tokenTooltip = $derived(telemetryBreakdownTitle(agentMeta?.usage_total));
  const showToolsUi = $derived(showAgentToolsUi && toolCalls.length > 0);
  const showTokensUi = $derived(
    showAgentTokensUi && (outputTokens > 0 || inputTokensIncl > 0 || Boolean(costLabel) || Boolean(elapsedLabel))
  );
  // What Hiro felt and did with it
  const felt = $derived(showFeelingsUi ? feltLines(message) : []);

  function press(touch: boolean) {
    if (touch) ontouch?.();
    onreplay?.();
  }
</script>

<div
  class={cn('group/message flex w-full items-start gap-2', isUser && 'flex-row-reverse', hasEmojis && 'mb-4')}
  data-message={message.id}
  in:fly={{ y: 8, duration: 160 }}
>
  {#if picture}
    <!-- Not on a phone: its width goes to the words, and the side and the colour already say who wrote it -->
    <div class="hidden w-12 shrink-0 sm:block">
      {#if pictureDrawn}<Avatar name={picture.name} src={picture.src} class="size-12 text-base" />{/if}
    </div>
  {/if}
  <!-- A press on Hiro's message shows it again on its face; the button beside it is the same, for the keyboard. On a
       touch screen a press also shows any message's actions. -->
  <div
    {@attach (onreplay || ontouch) && pressMessage(press)}
    class={cn(
      onreplay && 'cursor-pointer',
      replaying && 'outline-2 -outline-offset-2 outline-primary',
      found && 'outline-3 outline-offset-2 outline-warning',
      'relative grid max-w-[min(85%,36rem)] min-w-0 grid-cols-[minmax(0,1fr)] gap-1.5 rounded-2xl px-4 py-2.5 shadow-sm',
      isUser
        ? 'bg-primary text-primary-foreground'
        : 'border border-border bg-secondary text-secondary-foreground dark:border-border dark:bg-secondary/40 dark:text-foreground dark:ring-1 dark:ring-border/80'
    )}
  >
    {#if onreply && onemoji}
      <MessageActions own={emojis.person} {onreply} {onemoji} shown={actionsShown} class={isUser ? 'right-2' : 'left-2'} />
    {/if}
    {#if started}
      <div class="flex flex-wrap items-center gap-1.5 text-xs text-primary">
        <BellRing class="size-3.5" aria-hidden="true" />
        <span class="font-medium">Started by Hiro</span>
        {#if startedByHiroWords(started)}
          <span class="text-muted-foreground">· {startedByHiroWords(started)}</span>
        {/if}
      </div>
    {/if}
    {#if skills.length}
      <SkillMarks marks={skills} />
    {/if}
    {#if showToolsUi}
      <AgentToolStack tools={toolCalls} />
    {/if}
    {#if quote}
      <MessageQuote {quote} {person} onpress={onquote} accent={!isUser} />
    {/if}
    {#if textBody}
      <MessageText text={textBody} markdown={!isUser} linkClass={isUser ? '' : 'text-primary'} />
    {:else}
      <p class="font-sans text-sm opacity-80">{audioItem ? 'Voice message' : 'No text body'}</p>
    {/if}
    {#if card}
      <LinkCard {card} />
    {/if}
    {#if showTokensUi || felt.length || message.created_at}
      <!-- What Hiro felt on one line, the tokens on the next, then the time. A bubble too narrow for what Hiro felt (the
           floating window) breaks between its parts. -->
      <div class={cn('flex min-w-0 flex-col gap-1 pt-0.5', isUser ? 'items-end' : 'items-start')}>
        {#if felt.length}
          <div class={cn('flex min-w-0 flex-wrap items-center gap-1.5', isUser && 'justify-end')}>
            <FeltLines lines={felt} />
          </div>
        {/if}
        {#if showTokensUi}
          <AgentTokenCounter
            inputValue={inputTokensIncl}
            outputValue={outputTokens}
            {costLabel}
            {elapsedLabel}
            animate={tokenCountAnimates}
            tooltip={tokenTooltip}
            className={isUser ? 'text-primary-foreground/85' : CAT.text[6]}
            costClassName={cn('font-semibold', isUser ? 'text-primary-foreground' : CAT.text[5])}
          />
        {/if}
        {#if message.created_at}
          <span
            class={cn(
              'shrink-0 tabular-nums font-sans text-[10px] leading-none opacity-40',
              isUser ? 'opacity-50' : 'self-end'
            )}
          >
            {formatChatTimestamp(message.created_at)}
          </span>
        {/if}
      </div>
    {/if}
    <MessageEmojis {emojis} {person} class={isUser ? 'right-3' : 'left-3'} />
  </div>
  {#if audioItem && selectedChannelId}
    <ChatMessageAttachmentAudio
      channelId={Number(selectedChannelId)}
      externalMessageId={message.id}
      {audioItem}
      hiro={!isUser}
      grows={isUser ? 'left' : 'right'}
    />
  {/if}
  {#if making}<MessageInTheMaking {making} />{/if}
  {#if onreplay}
    <!-- Not on a phone, which has no room for it: a press on the message does it -->
    <Button
      variant="ghost"
      size="icon-sm"
      class={cn(
        'hidden self-center rounded-full text-muted-foreground sm:inline-flex',
        !replaying && 'opacity-0 group-hover/message:opacity-100 focus-visible:opacity-100'
      )}
      aria-label={replaying ? 'Stop the replay' : "Replay on Hiro's face"}
      title={replaying ? 'Stop the replay' : "Replay on Hiro's face"}
      onclick={onreplay}
    >
      {#if replaying}<Square size={13} fill="currentColor" />{:else}<RotateCcw size={14} />{/if}
    </Button>
  {/if}
</div>
{#each ended as line (line)}
  <p class="text-center font-sans text-xs text-muted-foreground">{line}</p>
{/each}
