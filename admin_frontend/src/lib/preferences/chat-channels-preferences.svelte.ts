/**
 * Chats page tab + URL preferences (`?tab=` + optional `?channel_id=`).
 *
 * Tab handling uses `createTabPreferences` (Phase 2 §4a). The controller keeps
 * `selectedChannelId` runtime state and passes it into `setActiveTab` /
 * `syncNav` when the Messages tab is active.
 */
import { page } from '$app/state';
import { PREF_KEYS, type ChatChannelsTabPreference } from './keys';
import { createTabPreferences } from './create-tab-preferences.svelte';
import { tabIds } from '$lib/shell/nav';

export type ChatChannelsPreferences = {
  readonly activeTab: ChatChannelsTabPreference;
  initialize: () => void;
  readChannelIdFromLocation: () => string | null;
  setActiveTab: (tab: ChatChannelsTabPreference, channelId?: string | null) => Promise<void>;
  syncNav: (channelId: string | null) => Promise<void>;
  /** Open the tab the address names, or name the open one in it (create-tab-preferences). */
  followAddress: () => void;
};

export function createChatChannelsPreferences(): ChatChannelsPreferences {
  const allowed = tabIds<ChatChannelsTabPreference>('/chats');
  const tabs = createTabPreferences<ChatChannelsTabPreference>({
    storageKey: PREF_KEYS.chatChannelsActiveTab,
    // The page's first tab in this build: Messages while the Channels tab is hidden
    defaultTab: allowed[0] ?? 'messages',
    allowed,
    urlParamsToReset: ['channel_id']
  });

  function readChannelIdFromLocation(): string | null {
    return page.url.searchParams.get('channel_id')?.trim() || null;
  }

  function channelExtras(channelId: string | null | undefined): Record<string, string> {
    if (channelId?.trim()) {
      return { channel_id: channelId.trim() };
    }
    return {};
  }

  async function setActiveTab(
    tab: ChatChannelsTabPreference,
    channelId?: string | null
  ): Promise<void> {
    const extras = tab === 'messages' ? channelExtras(channelId) : {};
    await tabs.setActiveTab(tab, extras);
  }

  async function syncNav(channelId: string | null): Promise<void> {
    await setActiveTab(tabs.activeTab, channelId);
  }

  return {
    get activeTab() {
      return tabs.activeTab;
    },
    initialize: tabs.initialize,
    setActiveTab,
    syncNav,
    readChannelIdFromLocation,
    followAddress: tabs.followAddress
  };
}
