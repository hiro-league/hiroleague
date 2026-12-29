<script lang="ts">
  import { onMount } from 'svelte';
  import { onAddress } from '$lib/preferences/create-tab-preferences.svelte';
  import PageHeader from '$kit/ui/page-header.svelte';
  import PageTabs from '$kit/ui/page-tabs.svelte';
  import { fillHeight } from '$kit/ui/fill-height';
  import Avatar from '$kit/ui/avatar.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { SlidersHorizontal } from '@lucide/svelte';
  import { who } from '$kit/state/who.svelte';
  import { shownTabWords } from '$lib/shell/page-tabs';
  import ChatChannelsBrowse from '$lib/features/chat-channels/browse/ChatChannelsBrowse.svelte';
  import ChatChannelEditorModal from '$lib/features/chat-channels/edit/ChatChannelEditorModal.svelte';
  import ChatChannelsMessagesPanel from '$lib/features/chat-channels/messages/ChatChannelsMessagesPanel.svelte';
  import ChatOptionsPanel from '$lib/features/chat-channels/messages/ChatOptionsPanel.svelte';
  import FaceSpot from '$lib/features/chat-channels/face/FaceSpot.svelte';
  import { faceDock } from '$lib/features/chat-channels/face/face-dock.svelte';
  import { chatOverlay } from '$lib/features/chat-channels/overlay/chat-overlay-store.svelte';
  import ChatChannelDeleteModal from '$lib/features/chat-channels/modals/ChatChannelDeleteModal.svelte';
  import { getChatEngine } from '$lib/features/chat-channels/state/chat-engine-singleton.svelte';
  import {
    CHAT_CHANNELS_PANEL_IDS,
    CHAT_CHANNELS_TAB_IDS,
    CHAT_CHANNELS_TABLIST_LABEL
  } from '$lib/features/chat-channels/shared/chat-channels-a11y';
  import type { ChatChannelsTabPreference } from '$lib/preferences/keys';

  // Shared engine — the same instance the global overlay binds. The page does NOT
  // own its lifecycle: it leases polling while the Messages tab is on screen and
  // releases the lease on unmount, but never disposes the shared engine.
  const ctrl = getChatEngine();

  /** Boot restores tab/channel via `createChatChannelsPreferences()`. */
  onMount(() => {
    void ctrl.mount();
    return () => {
      ctrl.setPageMessagesActive(false);
      ctrl.leavePage();
    };
  });

  // Same-route deep links (e.g. the overlay's "open full page" → ?tab=messages
  // while already on /chats) only change the URL; onMount won't re-run, so pick
  // up the new tab/channel here.
  onAddress(ctrl.syncNavFromUrl);

  /** Lease live updates to the page only while the Messages tab is actually shown. */
  $effect(() => {
    ctrl.setPageMessagesActive(ctrl.activeTab === 'messages');
  });

  // The page's tabs, as the side menu has them (lib/shell/nav.ts), each naming its panel for screen readers
  const tabsShown = $derived(
    shownTabWords<ChatChannelsTabPreference>(who.me, '/chats').map((t) => ({
      ...t,
      htmlId: CHAT_CHANNELS_TAB_IDS[t.id],
      ariaControls: CHAT_CHANNELS_PANEL_IDS[t.id]
    }))
  );
  /** Only the messages while the Channels tab is hidden (the feature ledger's chat_channels). */
  const hasTabs = $derived(tabsShown.length > 1);

  // The right side holds one panel at a time: Hiro, or the options (hidden at every visit). Hiro is there while the face
  // is docked on this page, whichever button docked it: the one here, or the face's own.
  let optionsOpen = $state(false);
  const OPTIONS_ID = 'chat-options';
  /** Only Hiro has a body so far. */
  const hasFace = $derived(ctrl.selectedCharacterId === 'hiro' && ctrl.activeTab === 'messages');
  const faceShown = $derived(hasFace && faceDock.spotKind === 'page');
  $effect(() => {
    if (faceShown) optionsOpen = false;
  });

  function toggleFace() {
    if (faceShown) return faceDock.makeSmall();
    // There is one face, and the chat window takes it while it is open
    chatOverlay.close();
    faceDock.dock();
  }

  function toggleOptions() {
    if (!optionsOpen && faceShown) faceDock.makeSmall();
    optionsOpen = !optionsOpen;
  }
</script>

<!-- The conversation takes the window's height: less of the page's own margins above and below it. -->
<section class={['@container -mb-2 flex min-h-0 flex-col md:-mb-4', !hasTabs && 'md:-mt-4']}>
  {#snippet sideButtons()}
    {#if hasFace}
      <Button
        variant="outline"
        size="icon-lg"
        aria-label="Hiro"
        aria-expanded={faceShown}
        title={faceShown ? 'Hide Hiro' : 'Show Hiro'}
        onclick={toggleFace}
      >
        <Avatar name="Hiro" src={ctrl.messagesHeaderPhotoSrc} class="size-6 text-xs" />
      </Button>
    {/if}
    <Button
      variant="outline"
      size="icon-lg"
      aria-label="Chat options"
      aria-expanded={optionsOpen}
      aria-controls={optionsOpen ? OPTIONS_ID : undefined}
      title={optionsOpen ? 'Hide the options' : 'Show the options'}
      onclick={toggleOptions}
    >
      <SlidersHorizontal />
    </Button>
  {/snippet}
  {#snippet tabStrip()}
    <PageTabs
      label={CHAT_CHANNELS_TABLIST_LABEL}
      tabs={tabsShown}
      value={ctrl.activeTab}
      onchange={(id) => void ctrl.setActiveTab(id)}
    />
  {/snippet}
  <!-- With no tabs, a wide window has nothing to put here: the top bar names the page. -->
  <div class={hasTabs ? '' : 'md:hidden'}>
    <PageHeader title="Chats" tabs={hasTabs ? tabStrip : undefined} sticky={false}>
      {#snippet actions()}<div class="flex gap-2 md:hidden">{@render sideButtons()}</div>{/snippet}
    </PageHeader>
  </div>

  {#if hasTabs}
  <div
    id={CHAT_CHANNELS_PANEL_IDS.channels}
    class="flex min-h-0 min-w-0 flex-1 flex-col"
    role="tabpanel"
    aria-labelledby={CHAT_CHANNELS_TAB_IDS.channels}
    hidden={ctrl.activeTab !== 'channels'}
  >
    <ChatChannelsBrowse
      channels={ctrl.channels}
      channelsLoading={ctrl.channelsLoading}
      channelsError={ctrl.channelsError}
      onRefresh={ctrl.loadChannels}
      onAddChannel={ctrl.openCreate}
      onOpenMessages={(row) => void ctrl.openMessages(row)}
      onEditChannel={ctrl.openEdit}
      onDeleteChannel={(row) => (ctrl.deleteTarget = row)}
    />
  </div>
  {/if}
  <!-- The conversation fills the window down to its bottom: only the messages scroll, so the tabs,
       the composer and Hiro's face stay where they are. Hiro and the options open in the free room at its right,
       and Hiro fills its width; a window with none gives them some of the conversation's. On a phone Hiro is above the
       conversation, and the options lie over it. -->
  <div
    id={CHAT_CHANNELS_PANEL_IDS.messages}
    use:fillHeight={8}
    class="relative flex min-h-0 min-w-0 flex-col gap-2 md:flex-row"
    role={hasTabs ? 'tabpanel' : undefined}
    aria-labelledby={hasTabs ? CHAT_CHANNELS_TAB_IDS.messages : undefined}
    hidden={ctrl.activeTab !== 'messages'}
  >
    <ChatChannelsMessagesPanel {ctrl} class="max-w-[1065px] @min-[1420px]:w-[1065px] @min-[1420px]:flex-none" />
    <div class="order-3 hidden shrink-0 flex-col gap-2 md:flex @min-[1420px]:order-2">{@render sideButtons()}</div>
    {#if hasFace}
      <FaceSpot
        kind="page"
        class="order-first aspect-[5/4] max-h-full w-full max-w-[180px] self-center md:order-2 md:w-72 md:max-w-none md:self-start @min-[1420px]:order-3 @min-[1420px]:w-auto @min-[1420px]:min-w-0 @min-[1420px]:flex-1"
      />
    {/if}
    {#if optionsOpen}
      <ChatOptionsPanel
        id={OPTIONS_ID}
        {ctrl}
        class="absolute inset-y-0 right-0 z-20 w-72 max-w-full shrink-0 rounded-lg md:static md:order-2 @min-[1420px]:order-3"
      />
    {/if}
  </div>
</section>

<!-- The toast host is the shell's, as it serves the floating window too. Channel CRUD modals stay here (page-only). -->

<ChatChannelEditorModal
  open={ctrl.formOpen}
  title={ctrl.formTitle}
  busy={ctrl.busy}
  formMode={ctrl.formMode}
  bind:form={ctrl.form}
  bind:pendingPhotoDataUrl={ctrl.pendingPhotoDataUrl}
  modalChannelPhotoSrc={ctrl.modalChannelPhotoSrc}
  formError={ctrl.formError}
  characters={ctrl.characters}
  characterLabel={ctrl.characterLabel}
  onBeforeClose={ctrl.channelFormBeforeClose}
  onDismiss={() => ctrl.finalizeChannelForm()}
  onCancelExplicit={() => void ctrl.cancelChannelFormExplicit()}
  onSubmit={() => void ctrl.submitForm()}
/>

<ChatChannelDeleteModal
  target={ctrl.deleteTarget}
  busy={ctrl.busy}
  onClose={() => ctrl.closeDelete()}
  onConfirm={() => void ctrl.submitDelete()}
/>
