<script lang="ts">
  // Everything about the chat that isn't the chat, in one panel that is hidden until its button is pressed: what goes
  // with your messages, how the conversation is shown and heard, and (the dev admin only) the test replies.
  // Built from: the kit's Subtabs, PanelSection, PanelRow and HelpTip, shadcn's Button, Switch and Toggle Group.
  import { CircleAlert } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Switch } from '$kit/components/ui/switch/index.js';
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import * as Tooltip from '$kit/components/ui/tooltip/index.js';
  import { Resource } from '$kit/state/resource.svelte';
  import { who } from '$kit/state/who.svelte';
  import HelpTip from '$kit/ui/help-tip.svelte';
  import PanelRow from '$kit/ui/panel-row.svelte';
  import PanelSection from '$kit/ui/panel-section.svelte';
  import Subtabs from '$kit/ui/subtabs.svelte';
  import { alwaysOnLabels, getHiroTools } from '$lib/api/preferences';
  import FaceSwitches from '$lib/features/chat-channels/face/FaceSwitches.svelte';
  import PlaybackSpeedButton from '$lib/features/chat-channels/messages/PlaybackSpeedButton.svelte';
  import type { ChatChannelsPageController } from '$lib/features/chat-channels/state/chat-channels-controller.svelte';
  import { cn } from '$lib/utils';

  type Props = {
    ctrl: ChatChannelsPageController;
    id?: string;
    class?: string;
  };
  let { ctrl, id, class: cls = '' }: Props = $props();

  // The tools that stay on with agent tools off, named beside the switch (read when the panel opens)
  const hiroTools = new Resource(() => getHiroTools());
  const stayOn = $derived(alwaysOnLabels(hiroTools.data ?? []));

  // The face test (Hiro Row 1 - Body): the dev admin only, never built into the live one, where there are no tabs.
  const hasTest = $derived(import.meta.env.DEV && !!who.me?.owner);
  const tabs = [
    { id: 'options', label: 'Options' },
    { id: 'test', label: 'Test replies' }
  ] as const;

  // What shows on the messages: each is picked on its own
  const SHOWN = [
    { key: 'showFeelingsUi', label: 'Feelings' },
    { key: 'showAgentToolsUi', label: 'Tool stack' },
    { key: 'showAgentTokensUi', label: 'Tokens and cost' }
  ] as const;
  const ITEM =
    'h-7 flex-auto px-2 text-xs data-[state=on]:border-primary data-[state=on]:bg-primary/15 data-[state=on]:text-foreground';
  const shown = $derived(SHOWN.filter((s) => ctrl[s.key]).map((s) => s.key as string));
  const show = (picked: string[]) => {
    for (const s of SHOWN) ctrl[s.key] = picked.includes(s.key);
  };

  let tab = $state<(typeof tabs)[number]['id']>('options');
</script>

<aside
  {id}
  class={cn('flex flex-col gap-3 overflow-y-auto border bg-card p-3 font-sans text-sm shadow-sm', cls)}
  aria-label="Chat options"
>
  {#if hasTest}
    <Subtabs ariaLabel="Chat options" {tabs} active={tab} onSelect={(id) => (tab = id)} class="shrink-0" />
  {/if}
  {#if tab === 'options'}
    <!-- Permissions phase 2: writing to Hiro from the admin stays the owner's, and so does what goes with it -->
    {#if who.me?.owner}
      <PanelSection title="Your messages">
        <PanelRow label="Get voice reply">
          {#if ctrl.voiceReplyCheckboxDisabled && ctrl.voiceReplyCheckboxHint}
            <Tooltip.Root>
              <Tooltip.Trigger class="inline-flex text-warning" aria-label="Why voice reply is off">
                <CircleAlert class="size-3.5" />
              </Tooltip.Trigger>
              <Tooltip.Content class="max-w-xs text-xs leading-relaxed">{ctrl.voiceReplyCheckboxHint}</Tooltip.Content>
            </Tooltip.Root>
          {/if}
          <Switch
            size="sm"
            bind:checked={ctrl.requestVoiceReplyUi}
            disabled={ctrl.voiceReplyCheckboxDisabled}
            aria-label="Get voice reply"
          />
        </PanelRow>
        <PanelRow
          label="Use knowledge"
          title="The reply also looks in the workspace's knowledge"
          checked={ctrl.useKnowledgeUi}
          onchange={(v) => (ctrl.useKnowledgeUi = v)}
        />
        <PanelRow label="Tools off">
          {#if stayOn.length}
            <HelpTip label="tools off" text={`${stayOn.join(', ')} ${stayOn.length > 1 ? 'stay' : 'stays'} on.`} />
          {/if}
          <Switch size="sm" bind:checked={ctrl.disableToolsUi} aria-label="Tools off" />
        </PanelRow>
        <FaceSwitches />
      </PanelSection>
    {/if}

    <PanelSection title="Show on messages">
      <ToggleGroup.Root
        type="multiple"
        variant="outline"
        size="sm"
        spacing={1}
        class="w-full"
        value={shown}
        onValueChange={show}
        aria-label="Show on messages"
      >
        {#each SHOWN as s (s.key)}
          <ToggleGroup.Item value={s.key} class={ITEM}>{s.label}</ToggleGroup.Item>
        {/each}
      </ToggleGroup.Root>
    </PanelSection>
    <PanelSection title="Conversation">
      <PanelRow label="Playback speed"><PlaybackSpeedButton /></PanelRow>
    </PanelSection>
  {:else if import.meta.env.DEV}
    {#await import('$lib/features/chat-channels/face/FaceTestStrip.svelte') then test}
      <test.default {ctrl} />
    {/await}
  {/if}
</aside>
