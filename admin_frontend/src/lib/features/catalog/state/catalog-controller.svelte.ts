import {
  listCatalogModels,
  listCatalogProviders,
  listLocalCatalogModels,
  type CatalogModelFilters,
  type CatalogModelRow,
  type CatalogProviderRow
} from '$lib/api/catalog';
import { createActiveProvidersStore } from '$lib/catalog/active-providers/active-providers-store.svelte';
import {
  catalogReloadSuccessMessage,
  reloadCatalogAndRefetch
} from '$lib/catalog/catalog-reload';
import { preserveStickyAnchor } from '$kit/ui/preserve-sticky-anchor';
import { useTableFilters } from '$kit/ui/table-filters.svelte';
import { asSortDirection, SortState } from '$kit/ui/sort.svelte';
import { createCatalogPreferences } from '$lib/preferences/catalog-preferences.svelte';
import type { CatalogTabPreference } from '$lib/preferences/keys';
import { createResource } from '$lib/state/create-resource.svelte';
import { Action } from '$kit/state/action.svelte';
import type { Notify } from '$kit/ui/toast.svelte';
import {
  AVAILABILITY_FILTER_IDS,
  filterModelsByAvailability,
  HOSTING_FILTER_IDS,
  MODEL_KIND_FILTER_IDS,
  modelSupportsCatalogKind,
  parseCommaList,
  type AvailabilityFilterId,
  type HostingFilterId,
  type ModelKindFilterId
} from '../shared/catalog-filter-ui';
import {
  MODEL_SORT_COLUMNS,
  PROVIDER_SORT_COLUMNS,
  sortModels,
  sortProviders
} from '../shared/catalog-sort';

export type CatalogController = ReturnType<typeof createCatalogController>;

function catalogModelDisplayNameMap(rows: CatalogModelRow[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const row of rows) {
    out[row.id] = row.display_name;
  }
  return out;
}

/** Per-provider catalog model count + supported kinds. These are intrinsic to the provider's
 *  catalog (independent of whether it is configured in this workspace), so the providers table
 *  shows them for every row — not just configured ones. */
export type CatalogProviderModelStats = { count: number; kinds: string[] };

function catalogProviderModelStats(
  rows: CatalogModelRow[]
): Record<string, CatalogProviderModelStats> {
  const acc = new Map<string, { count: number; kinds: Set<string> }>();
  for (const row of rows) {
    let entry = acc.get(row.provider_id);
    if (!entry) {
      entry = { count: 0, kinds: new Set() };
      acc.set(row.provider_id, entry);
    }
    entry.count += 1;
    if (row.model_kind) entry.kinds.add(row.model_kind);
    for (const extra of row.extra_kinds ?? []) entry.kinds.add(extra);
  }
  const order = [...MODEL_KIND_FILTER_IDS] as string[];
  const rank = (k: string) => {
    const i = order.indexOf(k);
    return i === -1 ? order.length : i;
  };
  const out: Record<string, CatalogProviderModelStats> = {};
  for (const [providerId, entry] of acc) {
    out[providerId] = { count: entry.count, kinds: [...entry.kinds].sort((a, b) => rank(a) - rank(b)) };
  }
  return out;
}

export function createCatalogController(notify: Notify) {
  const prefs = createCatalogPreferences();
  const activeProvidersStore = createActiveProvidersStore(notify);

  const modelFilters = useTableFilters({
    keys: ['provider_id', 'model_class', 'model_kind', 'hosting', 'availability'] as const,
    urlSync: true
  });

  const providerSort = new SortState({
    allowed: PROVIDER_SORT_COLUMNS,
    initial: 'provider'
  });

  const modelSort = new SortState({
    allowed: MODEL_SORT_COLUMNS,
    initial: 'model',
    url: true
  });

  let catalogVersion = $state<string | null>(null);
  /** All bundled models — used to resolve recommended_models ids to display names on the providers tab. */
  let catalogModelDisplayNames = $state<Record<string, string>>({});
  /** Per-provider catalog model count + kinds (shown for every provider row, active or not). */
  let catalogModelStatsByProvider = $state<Record<string, CatalogProviderModelStats>>({});

  const providersResource = createResource(
    async () => (await listCatalogProviders()),
    {
      initial: [] as CatalogProviderRow[],
      errorPrefix: 'Failed to load catalog providers.',
      initialLoading: true
    }
  );

  // Local in-process models (rerankers today) are merged into the browse as read-only
  // hosting:local rows. They have no model_class, so a class filter excludes them; the hosting
  // and provider/kind filters are applied here to mirror the catalog list.
  async function loadLocalModels(): Promise<CatalogModelRow[]> {
    if (modelFilters.filters.model_class.trim()) return [];
    const hostings = HOSTING_FILTER_IDS.filter((h) => isHostingSelected(h));
    if (hostings.length === 1 && hostings[0] !== 'local') return [];
    const kinds = selectedModelKinds();
    const rows = await listLocalCatalogModels(kinds.length === 1 ? kinds[0] : undefined);
    let list = rows;
    if (kinds.length > 1) {
      list = list.filter((m) => kinds.some((k) => modelSupportsCatalogKind(m, k)));
    }
    const prov = modelFilters.filters.provider_id.trim();
    if (prov) list = list.filter((m) => m.provider_id === prov);
    return list;
  }

  async function fetchCatalogModels(): Promise<CatalogModelRow[]> {
    const fetchFilters = catalogFetchFilters();
    const kinds = selectedModelKinds();
    const [payload, localRows] = await Promise.all([
      listCatalogModels(fetchFilters),
      loadLocalModels()
    ]);
    catalogVersion = payload.catalog_version;
    let list = payload.models;
    if (kinds.length > 1) {
      list = list.filter((m) => kinds.some((k) => modelSupportsCatalogKind(m, k)));
    }
    return [...list, ...localRows];
  }

  const modelsResource = createResource(fetchCatalogModels, {
    initial: [] as CatalogModelRow[],
    errorPrefix: 'Failed to load catalog models.'
  });

  const catalogReload = new Action();

  async function reloadBundledCatalog() {
    const result = await catalogReload.run(async () => {
      const done = await reloadCatalogAndRefetch([]);
      providersResource.replace(done.providers);
      const indexRows: CatalogModelRow[] = [];
      for (const list of Object.values(done.modelsByKind)) {
        if (list) indexRows.push(...list);
      }
      catalogModelDisplayNames = catalogModelDisplayNameMap(indexRows);
      catalogModelStatsByProvider = catalogProviderModelStats(indexRows);
      await activeProvidersStore.load({ silent: true });
      if (prefs.activeTab === 'models') {
        await modelsResource.load({ silent: true });
      }
      return done;
    });
    if (catalogReload.error) notify('error', catalogReload.error);
    else if (result) {
      const message = catalogReloadSuccessMessage(result.reload);
      if (message) notify('success', message);
    }
  }

  const providerLabels = $derived(
    providersResource.data.reduce<Record<string, string>>((acc, provider) => {
      acc[provider.id] = `${provider.display_name} (${provider.id})`;
      return acc;
    }, {})
  );

  // Merged tab row source: every catalog provider, plus any configured provider that isn't in the
  // bundled catalog (built-in `local`, custom local endpoints) mapped into a minimal catalog row so
  // it still appears and sorts. Catalog columns (credential env, recommended, updated) stay empty
  // for those extras; their configured columns come from the active-providers join by provider_id.
  const mergedProviders = $derived.by(() => {
    const catalog = providersResource.data;
    const known = new Set(catalog.map((p) => p.id));
    const extras = activeProvidersStore.rows
      .filter((row) => !known.has(row.provider_id))
      .map(
        (row): CatalogProviderRow => ({
          id: row.provider_id,
          display_name: row.display_name,
          hosting: row.hosting
        })
      );
    return [...catalog, ...extras];
  });

  const providerCounts = $derived(
    mergedProviders.reduce(
      (acc, provider) => {
        acc.total += 1;
        if (provider.hosting === 'cloud') acc.cloud += 1;
        if (provider.hosting === 'local') acc.local += 1;
        return acc;
      },
      { total: 0, cloud: 0, local: 0 }
    )
  );

  const recommendedCatalogModelIds = $derived(
    new Set(
      providersResource.data.flatMap((p) =>
        p.recommended_models ? Object.values(p.recommended_models).filter(Boolean) : []
      )
    )
  );

  const configuredWorkspaceProviderIds = $derived(activeProvidersStore.configuredProviderIds);

  const sortedProviders = $derived(
    sortProviders(
      mergedProviders,
      providerSort.key ?? 'provider',
      asSortDirection(providerSort.direction),
      configuredWorkspaceProviderIds
    )
  );

  const filteredModels = $derived(
    filterModelsByAvailability(
      modelsResource.data,
      selectedAvailabilityFilters(),
      configuredWorkspaceProviderIds
    )
  );

  const sortedModels = $derived(
    sortModels(
      filteredModels,
      modelSort.key ?? 'model',
      asSortDirection(modelSort.direction),
      providerLabels,
      configuredWorkspaceProviderIds
    )
  );

  const hasModelFilters = $derived.by(() => {
    const f = modelFilters.filters;
    return Boolean(
      f.provider_id.trim() ||
        f.model_class.trim() ||
        f.model_kind.trim() ||
        f.hosting.trim() ||
        f.availability.trim()
    );
  });

  function selectedAvailabilityFilters(): AvailabilityFilterId[] {
    const selected = new Set(parseCommaList(modelFilters.filters.availability));
    return AVAILABILITY_FILTER_IDS.filter((id) => selected.has(id));
  }

  function selectedModelKinds(): ModelKindFilterId[] {
    const selected = new Set(parseCommaList(modelFilters.filters.model_kind));
    return MODEL_KIND_FILTER_IDS.filter((k) => selected.has(k));
  }

  function isModelKindSelected(kind: ModelKindFilterId): boolean {
    return parseCommaList(modelFilters.filters.model_kind).includes(kind);
  }

  function isHostingSelected(hosting: HostingFilterId): boolean {
    return parseCommaList(modelFilters.filters.hosting).includes(hosting);
  }

  function isAvailabilitySelected(availability: AvailabilityFilterId): boolean {
    return parseCommaList(modelFilters.filters.availability).includes(availability);
  }

  function catalogFetchFilters(): CatalogModelFilters {
    const kinds = selectedModelKinds();
    const out: CatalogModelFilters = {};
    const prov = modelFilters.filters.provider_id.trim();
    if (prov) out.provider_id = prov;
    const mc = modelFilters.filters.model_class.trim();
    if (mc) out.model_class = mc;
    const hostings = HOSTING_FILTER_IDS.filter((h) => isHostingSelected(h));
    if (hostings.length === 1) out.hosting = hostings[0];
    if (kinds.length === 1) out.model_kind = kinds[0];
    return out;
  }

  async function loadCatalogModelIndex() {
    try {
      const payload = await listCatalogModels();
      const rows = payload?.models ?? [];
      catalogModelDisplayNames = catalogModelDisplayNameMap(rows);
      catalogModelStatsByProvider = catalogProviderModelStats(rows);
      if (payload?.catalog_version) {
        catalogVersion = payload.catalog_version;
      }
    } catch {
      catalogModelDisplayNames = {};
      catalogModelStatsByProvider = {};
    }
  }

  async function switchTab(tab: CatalogTabPreference) {
    await prefs.setActiveTab(tab);
    await tabOpened(tab);
  }

  /** The address after a navigation: a tab it opens (the side menu's icon) loads as a click on the page's own tab. */
  function followAddress() {
    const before = prefs.activeTab;
    prefs.followAddress();
    if (prefs.activeTab !== before) void tabOpened(prefs.activeTab);
  }

  async function tabOpened(tab: CatalogTabPreference) {
    void activeProvidersStore.load({ silent: true });
    if (tab === 'models' && modelsResource.data.length === 0 && !modelsResource.loading) {
      await modelsResource.load();
    }
  }

  async function refreshCatalogProviders() {
    await Promise.all([providersResource.load(), loadCatalogModelIndex()]);
    await activeProvidersStore.load({ silent: true });
  }

  async function openModelsForProvider(providerId: string) {
    modelFilters.set('provider_id', providerId);
    await prefs.setActiveTab('models');
    await modelsResource.load();
  }

  async function applyModelFilters() {
    if (prefs.activeTab !== 'models') {
      await prefs.setActiveTab('models');
    }
    // Filter changes resize the rendered list; the anchor helper keeps the
    // sticky table head at the same viewport y so we don't snap back to top.
    await preserveStickyAnchor(() => modelsResource.load());
  }

  async function clearModelFilters() {
    modelFilters.reset();
    await applyModelFilters();
  }

  async function toggleModelKindFilter(kind: ModelKindFilterId) {
    const set = new Set(parseCommaList(modelFilters.filters.model_kind));
    if (set.has(kind)) {
      set.delete(kind);
    } else {
      set.add(kind);
    }
    modelFilters.set('model_kind', [...set].join(','));
    await applyModelFilters();
  }

  async function toggleHostingFilter(hosting: HostingFilterId) {
    const set = new Set(parseCommaList(modelFilters.filters.hosting));
    if (set.has(hosting)) {
      set.delete(hosting);
    } else {
      set.add(hosting);
    }
    modelFilters.set('hosting', [...set].join(','));
    await applyModelFilters();
  }

  function toggleAvailabilityFilter(availability: AvailabilityFilterId) {
    const set = new Set(parseCommaList(modelFilters.filters.availability));
    if (set.has(availability)) {
      set.delete(availability);
    } else {
      set.add(availability);
    }
    modelFilters.set('availability', [...set].join(','));
  }

  async function initialize() {
    prefs.initialize();
    await Promise.all([
      providersResource.load(),
      loadCatalogModelIndex(),
      activeProvidersStore.load()
    ]);
    if (prefs.activeTab === 'models') {
      await modelsResource.load();
    }
  }

  return {
    get activeTab() {
      return prefs.activeTab;
    },
    get providers() {
      return providersResource.data;
    },
    get sortedProviders() {
      return sortedProviders;
    },
    get models() {
      return modelsResource.data;
    },
    get filteredModels() {
      return filteredModels;
    },
    get sortedModels() {
      return sortedModels;
    },
    get catalogVersion() {
      return catalogVersion;
    },
    get providersLoading() {
      return providersResource.loading;
    },
    get modelsLoading() {
      return modelsResource.loading;
    },
    get providersError() {
      return providersResource.error;
    },
    get modelsError() {
      return modelsResource.error;
    },
    get catalogReloadBusy() {
      return catalogReload.busy;
    },
    get providerLabels() {
      return providerLabels;
    },
    get providerCounts() {
      return providerCounts;
    },
    get recommendedCatalogModelIds() {
      return recommendedCatalogModelIds;
    },
    get catalogModelDisplayNames() {
      return catalogModelDisplayNames;
    },
    get catalogModelStatsByProvider() {
      return catalogModelStatsByProvider;
    },
    get configuredWorkspaceProviderIds() {
      return configuredWorkspaceProviderIds;
    },
    get activeProvidersStore() {
      return activeProvidersStore;
    },
    get modelFilters() {
      return modelFilters;
    },
    get providerSort() {
      return providerSort;
    },
    get modelSort() {
      return modelSort;
    },
    get hasModelFilters() {
      return hasModelFilters;
    },
    isModelKindSelected,
    isHostingSelected,
    isAvailabilitySelected,
    switchTab,
    followAddress,
    refreshCatalogProviders,
    openModelsForProvider,
    applyModelFilters,
    clearModelFilters,
    toggleModelKindFilter,
    toggleHostingFilter,
    toggleAvailabilityFilter,
    loadModels: () => modelsResource.load(),
    reloadBundledCatalog,
    initialize
  };
}
