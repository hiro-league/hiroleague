<script lang="ts">
  import { BarChart3, FileX2, ImageIcon, RefreshCw, Wrench } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import {
    cycleChatAudioSpeed,
    formatChatAudioSpeedLabel,
    chatAudioPlaybackRate
  } from '$lib/features/chat-channels/chat-audio-coordinator';
  import type { ChatChannelsPageController } from '$lib/features/chat-channels/state/chat-channels-controller.svelte';
  import { chatLabel } from '$lib/features/chat-channels/shared/chat-label';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import { cn } from '$lib/utils';

  type Props = {
    ctrl: ChatChannelsPageController;
    dense: boolean;
    onChannelChange: () => void | Promise<void>;
    onRefresh: () => void | Promise<void>;
    /** On the page's header line, beside the tabs: one row, the channel's picture small. */
    inline?: boolean;
  };

  let { ctrl, dense, onChannelChange, onRefresh, inline = false }: Props = $props();

  const audioSpeedLabel = $derived(formatChatAudioSpeedLabel($chatAudioPlaybackRate));
</script>

<div
  class={cn(
    'flex min-w-0 gap-3',
    inline ? 'flex-wrap items-center' : 'shrink-0 flex-col sm:flex-row sm:items-center sm:justify-between'
  )}
>
  {#if !dense}
    <!-- On a phone's header line the picker and Hiro's face already name the channel: its picture and name hide. -->
    <div class={cn('min-w-0 items-center', inline ? 'hidden gap-2 sm:flex' : 'flex gap-3')}>
      {#if ctrl.messagesHeaderPhotoSrc}
        <img
          src={ctrl.messagesHeaderPhotoSrc}
          alt=""
          class={cn('shrink-0 border bg-muted object-cover', inline ? 'size-8 rounded-lg' : 'size-14 rounded-xl')}
          title={ctrl.messagesHeaderChannelHint}
        />
      {:else}
        <div
          class={cn(
            'flex shrink-0 items-center justify-center border border-dashed bg-muted text-muted-foreground',
            inline ? 'size-8 rounded-lg' : 'size-14 rounded-xl'
          )}
          aria-hidden="true"
          title={ctrl.messagesHeaderChannelHint}
        >
          <ImageIcon size={inline ? 16 : 24} />
        </div>
      {/if}
      <div class="min-w-0">
        {#if !inline}
          <h3 class="truncate text-lg font-semibold leading-tight" title={ctrl.messagesHeaderChannelHint}>
            {ctrl.messagesHeaderChannelName ?? 'Messages'}
          </h3>
        {/if}
        {#if ctrl.selectedChannelExists && ctrl.messagesHeaderCharacterName}
          <p class={cn('truncate font-sans text-sm leading-tight', !inline && 'mt-0.5')} title={ctrl.messagesHeaderChannelHint}>
            <span class="font-semibold text-foreground">{ctrl.messagesHeaderCharacterName}</span>
            {#if ctrl.messagesHeaderDeviceId}
              <span class="text-muted-foreground"> · </span>
              <span class="font-mono text-[11px] text-muted-foreground">{ctrl.messagesHeaderDeviceId}</span>
            {/if}
          </p>
        {:else}
          <span class={cn('block font-sans text-sm text-muted-foreground', !inline && 'mt-0.5')}>No chat selected</span>
        {/if}
      </div>
    </div>
  {/if}
  <div class={cn('flex flex-wrap items-center gap-2', dense ? 'w-full' : inline ? 'min-w-0' : 'shrink-0')}>
    {#if ctrl.channels.length > 0}
      <PickSelect
        class={cn('h-8 text-sm', dense ? 'w-full' : inline ? 'w-auto min-w-32 sm:min-w-40' : 'w-auto min-w-56')}
        label="Chat"
        value={ctrl.selectedChannelId ?? ''}
        options={ctrl.channels.map((channel) => ({ value: String(channel.id), label: chatLabel(channel) }))}
        onchange={(v) => {
          ctrl.selectedChannelId = v;
          onChannelChange();
        }}
      />
    {/if}
    <Button
      variant="destructive"
      size="icon"
      class="size-8"
      disabled={ctrl.busy || !ctrl.selectedChannelId || ctrl.channelsLoading}
      onclick={() => ctrl.openClearMessagesModal()}
      aria-label="Clear chat"
      title="Remove all messages in this chat"
    >
      <FileX2 size={15} />
    </Button>
    <Button variant="outline" onclick={cycleChatAudioSpeed} title="Cycle playback speed (applies to all clips)">
      {audioSpeedLabel}
    </Button>
    <Button
      variant="outline"
      size="icon"
      class={cn(!ctrl.showAgentTokensUi && 'opacity-50')}
      aria-label={ctrl.showAgentTokensUi ? 'Hide message stats' : 'Show message stats'}
      aria-pressed={ctrl.showAgentTokensUi}
      title={ctrl.showAgentTokensUi ? 'Hide stats: feelings, tokens & cost' : 'Show stats: feelings, tokens & cost'}
      onclick={() => {
        ctrl.showAgentTokensUi = !ctrl.showAgentTokensUi;
      }}
    >
      <BarChart3 size={15} />
    </Button>
    <Button
      variant="outline"
      size="icon"
      class={cn(!ctrl.showAgentToolsUi && 'opacity-50')}
      aria-label={ctrl.showAgentToolsUi ? 'Hide message tools' : 'Show message tools'}
      aria-pressed={ctrl.showAgentToolsUi}
      title={ctrl.showAgentToolsUi ? 'Hide tool stack' : 'Show tool stack'}
      onclick={() => {
        ctrl.showAgentToolsUi = !ctrl.showAgentToolsUi;
      }}
    >
      <Wrench size={15} />
    </Button>
    <Button
      variant="outline"
      size="icon"
      aria-label="Refresh messages"
      title="Refresh messages"
      onclick={() => onRefresh()}
    >
      <RefreshCw size={15} />
    </Button>
  </div>
</div>
