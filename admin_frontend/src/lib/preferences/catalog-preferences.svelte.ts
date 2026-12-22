import { PREF_KEYS, type CatalogTabPreference } from './keys';
import { createTabPreferences, type TabPreferences } from './create-tab-preferences.svelte';
import { tabIds } from '$lib/shell/nav';

export function createCatalogPreferences(): TabPreferences<CatalogTabPreference> {
  return createTabPreferences<CatalogTabPreference>({
    storageKey: PREF_KEYS.catalogActiveTab,
    defaultTab: 'providers',
    allowed: tabIds('/catalog'),
    urlParamsToReset: ['provider_id', 'model_kind', 'model_class', 'hosting', 'availability', 'sort', 'sort_dir']
  });
}
