import { errorMessage } from '$kit/api/client';
import {
  deleteChatChannel,
  listChatChannels,
  type ChatChannelRow,
  type ChatHistoryMessage,
  type ReplyTo
} from '$lib/api/chat-channels';
import { personPhotoSrc } from '$lib/api/people';
import { listCharacters, type CharacterRow } from '$lib/api/characters';
import type { ChatChannelFormFields } from '$lib/features/chat-channels/shared/chat-channel-form';
import { someoneElses, openingChat, ownChat } from '$lib/features/chat-channels/shared/opening-chat';
import { createChatChannelsPreferences } from '$lib/preferences/chat-channels-preferences.svelte';
import { Action } from '$kit/state/action.svelte';
import { poll } from '$kit/state/poll.svelte';
import { LIST_EVERY_MS } from '$lib/state/refresh';
import { toast } from '$kit/ui/toast.svelte';
import { createChatChannelsDialogs } from '$lib/features/chat-channels/state/chat-channels-dialogs.svelte';
import { createChatChannelsUiPrefs } from '$lib/features/chat-channels/state/chat-channels-ui-prefs.svelte';
import { createChatMessagesEngine } from '$lib/features/chat-channels/state/chat-messages-engine.svelte';
import { createChatCharacterResolved } from '$lib/features/chat-channels/state/chat-character-resolved.svelte';
import { createChatComposer } from '$lib/features/chat-channels/state/chat-composer.svelte';
import { createChatEmojis } from '$lib/features/chat-channels/state/chat-emojis.svelte';
import { createChatChannelForm } from '$lib/features/chat-channels/state/chat-channel-form.svelte';
import type { ChatChannelsTabPreference } from '$lib/preferences/keys';

/** Shared chat conversation engine — backs both the /chats Messages tab and the global overlay. */
export type ChatChannelsPageController = ReturnType<typeof createChatChannelsPageController>;

/** Chat channels Messages tab orchestration — URL prefs, REST, mic capture, modal wiring. Derived fields use getters per Svelte POJO-controller pattern. */
export function createChatChannelsPageController() {
  const nav = createChatChannelsPreferences();
  let selectedChannelId = $state<string | null>(null);
  let channels = $state<ChatChannelRow[]>([]);
  let characters = $state<CharacterRow[]>([]);
  let channelsLoading = $state(true);
  let channelsError = $state<string | null>(null);
  /** Create/edit channel form: its draft (dirty, undo, leave question), photo and submit. */
  const form = createChatChannelForm({
    getCharacters: () => characters,
    getChannels: () => channels,
    notify: toast.show,
    onSaved: () => refreshCurrent()
  });
  /** Delete in progress (the form's save has its own; `busy` is either). */
  const work = new Action();
  const busy = $derived(work.busy || form.busy);
  /** Confirm/delete/discard overlay flags live here so destructive UX rules stay centralized. */
  const dlg = createChatChannelsDialogs({ isBusy: () => busy });
  /** Composer/bubble UI toggles (use-knowledge, disable-tools, stats, tools) — localStorage-backed. */
  const uiPrefs = createChatChannelsUiPrefs();
  /**
   * Live-conversation engine — message list + polling loop + agent typing/voice state.
   * Leased on/off screen by both surfaces; reads the controller-owned channel id back
   * via `getSelectedChannelId`. Backs BOTH the /chats Messages tab and the global overlay.
   */
  const engine = createChatMessagesEngine({ getSelectedChannelId: () => selectedChannelId });
  /** Idempotent boot guard so the shared engine starts (load channels/chars) exactly once. */
  let started = false;

  const selectedChannel = $derived(
    selectedChannelId
      ? (channels.find((channel) => String(channel.id) === selectedChannelId) ?? null)
      : null
  );

  /** Resolved TTS config for the selected channel's character: whether a reply can come with a voice. */
  const charResolved = createChatCharacterResolved({ getSelectedChannel: () => selectedChannel });

  /** Message composer — draft box, mic capture, and the text/voice send flow. */
  const composer = createChatComposer({
    getSelectedChannelId: () => selectedChannelId,
    engine,
    uiPrefs,
    canSpeak: () => charResolved.canSpeak,
    notify: toast.show
  });

  const emojis = createChatEmojis({ engine, notify: toast.show });

  /** Character browse photo only (no channel thumbnail fallback). */
  const messagesHeaderPhotoSrc = $derived.by(() => {
    const ch = selectedChannel;
    if (!ch) return null;
    const row = characters.find((c) => c.id === ch.character_id);
    return row?.photo_data_url ?? null;
  });

  const messagesHeaderChannelName = $derived.by(() => selectedChannel?.name ?? null);

  const messagesHeaderCharacterName = $derived.by(() => {
    const ch = selectedChannel;
    if (!ch) return null;
    const row = characters.find((c) => c.id === ch.character_id);
    return row?.name ?? ch.character?.name ?? ch.character_id;
  });

  const messagesHeaderChannelHint = $derived.by(() => {
    const ch = selectedChannel;
    if (!ch) return '';
    const charPart = messagesHeaderCharacterName ? `${messagesHeaderCharacterName} · ` : '';
    return `${charPart}${ch.name} · id ${ch.id}`;
  });

  const notify = toast.show;

  /** Restore tab/channel from `createChatChannelsPreferences().initialize()`. */
  function initializeNavigation() {
    nav.initialize();
    // Only override the channel when the URL pins one. Otherwise keep whatever the
    // shared engine already has (e.g. the overlay picked a channel before /chats was
    // ever visited) and let `ensureSelectedChannel()` open the person's own chat.
    const fromUrl = nav.readChannelIdFromLocation();
    if (fromUrl) selectedChannelId = fromUrl;
  }

  async function syncUrl() {
    await nav.syncNav(selectedChannelId);
  }

  /**
   * Re-apply `?tab=`/`?channel_id=` after a *same-route* navigation. `mount()`'s
   * `initializeNavigation()` runs only once, so without this the global overlay's
   * "open full page" link (which pushes `?tab=messages` while already on /chats)
   * would update the URL but leave the strip stuck on Channels. Flipping the tab
   * here lets the live-updates lease effect load messages on its own.
   */
  function syncNavFromUrl() {
    nav.followAddress();
    const fromUrl = nav.readChannelIdFromLocation();
    if (fromUrl && fromUrl !== selectedChannelId) selectedChannelId = fromUrl;
    // The menu's Chats, pressed while someone else's chat is open: the person's own
    else if (!fromUrl && someoneElses(selectedChannel, channels)) void openOwnChat();
  }

  function ensureSelectedChannel(): string | null {
    if (selectedChannelId && channels.some((channel) => String(channel.id) === selectedChannelId)) {
      return selectedChannelId;
    }
    const opening = openingChat(channels);
    const nextChannelId = opening ? String(opening.id) : null;
    if (selectedChannelId !== nextChannelId) {
      engine.resetConversation();
    }
    selectedChannelId = nextChannelId;
    return selectedChannelId;
  }

  async function loadCharacters() {
    try {
      const payload = await listCharacters();
      characters = payload;
    } catch {
      characters = [];
    }
  }

  async function loadChannels({ silent = false } = {}) {
    if (!silent) {
      channelsLoading = true;
      channelsError = null;
    }
    try {
      const payload = await listChatChannels();
      channels = payload;
      channelsError = null;
      if (selectedChannelId && !channels.some((channel) => String(channel.id) === selectedChannelId)) {
        selectedChannelId = null;
        engine.resetConversation();
      }
    } catch (err) {
      channelsError = errorMessage(err);
    } finally {
      channelsLoading = false;
    }
  }

  async function loadMessages() {
    const channelId = ensureSelectedChannel();
    if (!channelId) {
      engine.clearConversation();
      charResolved.clear();
      return;
    }
    await engine.loadConversation(Number(channelId));
    void charResolved.refresh();
  }

  // No chat to show (the list couldn't be read, or the person hasn't written to Hiro yet): it is looked for until there
  // is one, since nothing on the page asks for it. An open chat's messages are the engine's to read on.
  poll(
    async () => {
      if (!started || channelsLoading) return;
      await loadChannels({ silent: true });
      if (ensureSelectedChannel()) await loadMessages();
    },
    LIST_EVERY_MS,
    () => engine.onScreen && selectedChannelId === null
  );

  async function refreshCurrent() {
    engine.resetPollErrors();
    await loadChannels();
    if (nav.activeTab === 'messages') {
      ensureSelectedChannel();
      await syncUrl();
      await loadMessages();
    }
  }

  async function setActiveTab(tab: ChatChannelsTabPreference) {
    if (tab === 'messages') {
      ensureSelectedChannel();
      await nav.setActiveTab(tab, selectedChannelId);
      await loadMessages();
      return;
    }
    await nav.setActiveTab(tab);
  }

  async function openMessages(row: ChatChannelRow) {
    const id = String(row.id);
    if (selectedChannelId !== id) {
      engine.resetConversation();
    }
    selectedChannelId = id;
    await nav.setActiveTab('messages', id);
    await loadMessages();
  }

  function characterLabel(id: string) {
    const row = characters.find((c) => c.id === id);
    return row ? `${row.name} — ${row.id}` : id;
  }

  function closeDelete() {
    dlg.closeDeleteModal();
  }

  async function submitDelete() {
    const target = dlg.deleteTarget;
    if (!target) return;

    await work.run(async () => {
      const deletedId = target.id;
      await deleteChatChannel(deletedId);
      notify('success', 'Channel deleted.');
      dlg.clearDeleteTarget();
      if (selectedChannelId === String(deletedId)) {
        selectedChannelId = null;
        engine.resetConversation();
      }
      await refreshCurrent();
    });
    if (work.error) notify('error', work.error);
  }

  /** Back from someone else's chat to the signed-in person's own; on the page, the address follows. */
  async function openOwnChat() {
    const own = ownChat(channels);
    if (own) await openMessages(own);
  }

  /** The page closes: someone else's chat stays open only there, never in the window that floats over every page. */
  function leavePage() {
    if (!someoneElses(selectedChannel, channels)) return;
    selectedChannelId = null;
    engine.resetConversation();
    void ensureConversationLoaded();
  }

  /**
   * One-time boot for the shared engine: message-engine runtime (visibility listener,
   * section-mounted flag) and the initial channel/character load. Safe to call from
   * both surfaces (page Messages tab and global overlay) — runs its body exactly once.
   * UI toggles are restored eagerly by `createChatChannelsUiPrefs()` at construction.
   */
  async function ensureStarted() {
    if (started) return;
    started = true;
    engine.startRuntime();
    await loadCharacters();
    await loadChannels();
  }

  /** /chats Messages tab entry — URL-driven channel restore. */
  async function mount() {
    // Before the first await: the page follows the address right after it mounts, from the tab restored here
    initializeNavigation();
    await ensureStarted();
    // A chat begun since the list was loaded (someone's first words to Hiro), opened from People: the list is loaded
    // again, or the page would open the person's own chat instead
    if (selectedChannelId && !channels.some((channel) => String(channel.id) === selectedChannelId)) await loadChannels();
    if (nav.activeTab === 'messages') {
      ensureSelectedChannel();
      await syncUrl();
      await loadMessages();
    }
  }

  /**
   * Global overlay entry — no URL writes (it floats over arbitrary pages). Ensures
   * a channel is selected and its messages are loaded once when the overlay opens.
   */
  async function ensureConversationLoaded() {
    await ensureStarted();
    ensureSelectedChannel();
    if (selectedChannelId && engine.messages.length === 0 && !engine.messagesLoading) {
      await loadMessages();
    }
  }

  /** Overlay channel switch / manual reload — same as the page minus URL sync. */
  async function reloadMessages() {
    await loadMessages();
  }

  /** The chats and the open one's messages again, without touching the URL (People emptied one). */
  async function refreshConversation() {
    engine.resetPollErrors();
    await loadChannels();
    ensureSelectedChannel();
    await loadMessages();
  }

  function dispose() {
    engine.dispose();
  }

  return {
    mount,
    dispose,

    // Shared-singleton surface (global overlay + page lease coordination).
    ensureConversationLoaded,
    reloadMessages,
    refreshConversation,
    setPageMessagesActive: engine.setPageMessagesActive,
    setOverlayActive: engine.setOverlayActive,

    loadChannels,
    refreshCurrent,
    setActiveTab,
    syncNavFromUrl,

    openMessages,
    openOwnChat,
    leavePage,

    characterLabel,
    openCreate: form.openCreate,
    openEdit: form.openEdit,

    channelFormBeforeClose: form.channelFormBeforeClose,
    finalizeChannelForm: form.finalizeChannelForm,
    cancelChannelFormExplicit: form.cancelChannelFormExplicit,

    submitForm: form.submitForm,

    closeDelete,

    submitDelete,

    submitDraftText: composer.submitDraftText,
    beginRecording: composer.beginRecording,
    finalizeRecording: composer.finalizeRecording,
    pauseRecording: composer.pauseRecording,
    resumeRecording: composer.resumeRecording,
    recordedMs: composer.recordedMs,
    recordingLevel: composer.recordingLevel,
    discardRecording: composer.discardRecording,
    disposeActiveRecording: composer.disposeActiveRecording,

    replyTo: composer.replyTo,
    cancelReply: composer.cancelReply,
    get replyingTo(): ReplyTo | null {
      return composer.replyingTo;
    },
    emojisOf: emojis.shown,
    pressEmoji: emojis.press,

    get activeTab() {
      return nav.activeTab;
    },

    /** Messages panel two-way binds read/write `$state` in this controller via getters/setters. */
    get selectedChannelId() {
      return selectedChannelId;
    },
    set selectedChannelId(v: string | null) {
      if (selectedChannelId !== v) {
        engine.resetConversation();
      }
      selectedChannelId = v;
    },
    get useKnowledgeUi() {
      return uiPrefs.useKnowledge;
    },
    set useKnowledgeUi(v: boolean) {
      uiPrefs.useKnowledge = v;
    },
    get disableToolsUi() {
      return uiPrefs.disableTools;
    },
    set disableToolsUi(v: boolean) {
      uiPrefs.disableTools = v;
    },
    get showAgentTokensUi() {
      return uiPrefs.showAgentTokens;
    },
    set showAgentTokensUi(v: boolean) {
      uiPrefs.showAgentTokens = v;
    },
    get showFeelingsUi() {
      return uiPrefs.showFeelings;
    },
    set showFeelingsUi(v: boolean) {
      uiPrefs.showFeelings = v;
    },
    get showAgentToolsUi() {
      return uiPrefs.showAgentTools;
    },
    set showAgentToolsUi(v: boolean) {
      uiPrefs.showAgentTools = v;
    },
    get draftMessage() {
      return composer.draftMessage;
    },
    set draftMessage(v: string) {
      composer.draftMessage = v;
    },

    get channels(): ChatChannelRow[] {
      return channels;
    },
    get channelsLoading(): boolean {
      return channelsLoading;
    },
    get channelsError(): string | null {
      return channelsError;
    },
    get messages(): ChatHistoryMessage[] {
      return engine.messages;
    },
    get messagesLoading(): boolean {
      return engine.messagesLoading;
    },
    /** The unbroken stretch of watching the chat now, or null: only what arrives within one is spoken. */
    get messagesWatch(): number | null {
      return engine.watch;
    },
    /** The messages this open page sent itself: only their replies are spoken. */
    get messagesSentHere(): ReadonlySet<string> {
      return engine.sentHere;
    },
    get messagesError(): string | null {
      return engine.messagesError;
    },
    get messagesSyncing(): boolean {
      return engine.syncing;
    },
    get agentTyping(): boolean {
      return engine.agentTyping;
    },
    get agentTryingAgain(): boolean {
      return engine.agentTryingAgain;
    },
    get agentVoiceGeneratingMessageId(): string | null {
      return engine.agentVoiceGeneratingMessageId;
    },
    beingTranscribed: engine.beingTranscribed,
    get liveUpdatesPaused(): boolean {
      return engine.liveUpdatesPaused;
    },
    get busy(): boolean {
      return busy;
    },
    get formOpen(): boolean {
      return form.formOpen;
    },

    get deleteTarget(): ChatChannelRow | null {
      return dlg.deleteTarget;
    },
    set deleteTarget(v: ChatChannelRow | null) {
      dlg.deleteTarget = v;
    },

    /** Why the microphone can't be used at this address (http); null: nothing to say. */
    get micRefused() {
      return composer.micRefused;
    },
    get recordingStartedAt(): number | null {
      return composer.recordingStartedAt;
    },
    get recordingPaused(): boolean {
      return composer.recordingPaused;
    },
    get composingBusy(): boolean {
      return composer.composingBusy;
    },

    get modalChannelPhotoSrc(): string | null {
      return form.modalChannelPhotoSrc;
    },
    get formTitle(): string {
      return form.formTitle;
    },
    get formMode(): 'create' | 'edit' {
      return form.formMode;
    },
    get form(): ChatChannelFormFields {
      return form.form;
    },
    set form(v: ChatChannelFormFields) {
      form.form = v;
    },
    get pendingPhotoDataUrl(): string | null {
      return form.pendingPhotoDataUrl;
    },
    set pendingPhotoDataUrl(v: string | null) {
      form.pendingPhotoDataUrl = v;
    },
    get formError(): string | null {
      return form.formError;
    },
    get characters(): CharacterRow[] {
      return characters;
    },

    /** The selected channel's character: Hiro's face shows for a character with a body. */
    get selectedCharacterId(): string | null {
      return selectedChannel?.character_id ?? null;
    },
    get selectedChannelExists(): boolean {
      return selectedChannel !== null;
    },
    get messagesHeaderPhotoSrc(): string | null {
      return messagesHeaderPhotoSrc;
    },
    get messagesHeaderChannelHint(): string {
      return messagesHeaderChannelHint;
    },
    get messagesHeaderChannelName(): string | null {
      return messagesHeaderChannelName;
    },
    /** Whose chat it is, for the picture beside their messages; "" when they left the family list. */
    get selectedPersonName(): string {
      return selectedChannel?.person_name?.trim() ?? '';
    },
    get selectedPersonPhoto(): string | null {
      return personPhotoSrc(selectedChannel?.person_id, selectedChannel?.person_photo);
    },
    /** Someone else's chat, opened from People: read here, not written in (a message is always its writer's own chat's). */
    get someoneElses(): boolean {
      return someoneElses(selectedChannel, channels);
    },

    /** Why no reply can come with a voice ('' when one can). */
    get noVoice(): string {
      return charResolved.noVoice;
    },

    get channelFormDirty(): boolean {
      return form.channelFormDirty;
    }
  };
}
