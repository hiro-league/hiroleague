<script lang="ts">
  import { fly } from 'svelte/transition';
  import { BellRing, Volume2 } from '@lucide/svelte';
  import {
    historyMessageFirstAudio,
    historyMessageText,
    type AgentMessageMetadata,
    type ChatHistoryMessage
  } from '$lib/api/chat-channels';
  import ChatMessageAttachmentAudio from '$lib/features/chat-channels/ChatMessageAttachmentAudio.svelte';
  import { formatChatTimestamp } from '$lib/features/chat-channels/chat-datetime';
  import AgentTokenCounter from '$lib/features/chat-channels/messages/AgentTokenCounter.svelte';
  import AgentToolStack from '$lib/features/chat-channels/messages/AgentToolStack.svelte';
  import SkillMarks from '$lib/features/chat-channels/messages/SkillMarks.svelte';
  import { byHiro, endings, skillMarks } from '$lib/features/chat-channels/messages/skill-marks';
  import LinkCard from '$lib/features/chat-channels/messages/LinkCard.svelte';
  import { linkCard } from '$lib/features/chat-channels/messages/link-card';
  import { messageParts } from '$lib/features/chat-channels/messages/message-links';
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
    agentVoiceGeneratingMessageId: string | null;
    showAgentTokensUi: boolean;
    showAgentToolsUi: boolean;
  };

  let {
    message,
    messages,
    inboundAgentMetaByReplyId,
    selectedChannelId,
    agentVoiceGeneratingMessageId,
    showAgentTokensUi,
    showAgentToolsUi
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
  // What Hiro felt and did with it, or why nothing showed: part of the stats, on the same button
  const felt = $derived(showAgentTokensUi ? feltLines(message) : []);
</script>

<div class={cn('flex w-full', isUser ? 'justify-end' : 'justify-start')} in:fly={{ y: 8, duration: 160 }}>
  <div
    class={cn(
      'grid max-w-full grid-cols-[minmax(0,1fr)] gap-1.5 rounded-2xl px-4 py-2.5 shadow-sm',
      isUser
        ? 'bg-primary text-primary-foreground'
        : 'border border-border bg-secondary text-secondary-foreground dark:border-border dark:bg-secondary/40 dark:text-foreground dark:ring-1 dark:ring-border/80'
    )}
  >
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
    {#if textBody}
      <div class="flex min-w-0 items-start gap-2">
        <p class="min-w-0 whitespace-pre-wrap break-words font-sans text-sm">
          {#each messageParts(textBody) as part, i (i)}{#if part.href}<a
                href={part.href}
                target="_blank"
                rel="noopener noreferrer"
                class={cn('underline underline-offset-2', !isUser && 'text-primary')}>{part.text}</a
              >{:else}{part.text}{/if}{/each}
        </p>
        {#if !isUser && !audioItem && agentVoiceGeneratingMessageId === message.id}
          <Volume2
            size={15}
            class="mt-0.5 shrink-0 animate-pulse opacity-75 [animation-duration:1800ms]"
            aria-label="Voice reply is being generated"
          />
        {/if}
      </div>
    {:else if !audioItem}
      <p class="whitespace-pre-wrap break-words font-sans text-sm opacity-80">No text body</p>
    {/if}
    {#if card}
      <LinkCard {card} />
    {/if}
    {#if audioItem && selectedChannelId}
      <ChatMessageAttachmentAudio
        channelId={Number(selectedChannelId)}
        externalMessageId={message.id}
        audioItem={audioItem}
      />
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
  </div>
</div>
{#each ended as line (line)}
  <p class="text-center font-sans text-xs text-muted-foreground">{line}</p>
{/each}
