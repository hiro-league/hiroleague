<script lang="ts">
  import { onMount } from 'svelte';
  import { onAddress } from '$lib/preferences/create-tab-preferences.svelte';
  import PageHeader from '$kit/ui/page-header.svelte';
  import PageTabs from '$kit/ui/page-tabs.svelte';
  import { fillHeight } from '$kit/ui/fill-height';
  import ChatMessagesToolbar from '$lib/features/chat-channels/messages/ChatMessagesToolbar.svelte';
  import { who } from '$kit/state/who.svelte';
  import { shownTabWords } from '$lib/shell/page-tabs';
  import ChatChannelsBrowse from '$lib/features/chat-channels/browse/ChatChannelsBrowse.svelte';
  import ChatChannelEditorModal from '$lib/features/chat-channels/edit/ChatChannelEditorModal.svelte';
  import ChatChannelsMessagesPanel from '$lib/features/chat-channels/messages/ChatChannelsMessagesPanel.svelte';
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
</script>

<section class="flex min-h-0 max-w-[1420px] flex-col">
  {#snippet tabStrip()}
    <PageTabs
      label={CHAT_CHANNELS_TABLIST_LABEL}
      tabs={tabsShown}
      value={ctrl.activeTab}
      onchange={(id) => void ctrl.setActiveTab(id)}
    />
  {/snippet}
  <PageHeader title="Chats" tabs={hasTabs ? tabStrip : undefined}>
    {#snippet actions()}
      {#if ctrl.activeTab === 'messages' && !ctrl.channelsLoading && !ctrl.channelsError}
        <ChatMessagesToolbar
          {ctrl}
          dense={false}
          inline
          onChannelChange={ctrl.handleChannelSelect}
          onRefresh={ctrl.refreshCurrent}
        />
      {/if}
    {/snippet}
  </PageHeader>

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
       the composer and Hiro's face stay where they are. -->
  <div
    id={CHAT_CHANNELS_PANEL_IDS.messages}
    use:fillHeight={24}
    class="flex min-h-0 min-w-0 flex-col"
    role={hasTabs ? 'tabpanel' : undefined}
    aria-labelledby={hasTabs ? CHAT_CHANNELS_TAB_IDS.messages : undefined}
    hidden={ctrl.activeTab !== 'messages'}
  >
    <ChatChannelsMessagesPanel
      {ctrl}
      onChannelChange={ctrl.handleChannelSelect}
      onRefresh={ctrl.refreshCurrent}
      toolbarInPage
    />
  </div>
</section>

<!-- Toast host + clear-messages modal moved to AdminShell so they serve the global
     overlay too (single shared engine). Channel CRUD modals stay here (page-only). -->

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
