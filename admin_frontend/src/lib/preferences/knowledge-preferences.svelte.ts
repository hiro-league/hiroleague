import { PREF_KEYS, type KnowledgeTabPreference } from './keys';
import { createTabPreferences, type TabPreferences } from './create-tab-preferences.svelte';
import { tabIds } from '$lib/shell/nav';

export type KnowledgeTabPreferences = TabPreferences<KnowledgeTabPreference>;

export function createKnowledgePreferences(): KnowledgeTabPreferences {
  return createTabPreferences<KnowledgeTabPreference>({
    storageKey: PREF_KEYS.knowledgeActiveTab,
    defaultTab: 'browse',
    allowed: tabIds('/knowledge')
  });
}
