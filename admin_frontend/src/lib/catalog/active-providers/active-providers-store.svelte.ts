import { listActiveProviders, type ActiveProviderRow } from '$lib/api/catalog';
import { createResource } from '$lib/state/create-resource.svelte';

/** The providers this workspace has a key or an address for, and which of them serve each kind of model. */
export function createActiveProvidersStore() {
  const listResource = createResource(
    async () => (await listActiveProviders()) ?? [],
    { initial: [] as ActiveProviderRow[], errorPrefix: 'Failed to load active providers.' }
  );
  let resolved = $state(false);

  const configuredProviderIds = $derived(new Set(listResource.data.map((row) => row.provider_id)));

  // Per-id lookup so the providers table can join catalog rows to their configured state.
  const rowsByProviderId = $derived(new Map(listResource.data.map((row) => [row.provider_id, row])));

  function activeProviderIdsFor(predicate: (row: ActiveProviderRow) => boolean): Set<string> {
    return new Set(listResource.data.filter(predicate).map((row) => row.provider_id));
  }

  async function load(options: { silent?: boolean } = {}) {
    await listResource.load({ silent: options.silent });
    // A timed reload that failed keeps the list it had, so what was known still is
    if (!listResource.error) resolved = true;
    else if (!options.silent) resolved = false;
  }

  return {
    get rows(): ActiveProviderRow[] {
      return listResource.data;
    },
    get loading(): boolean {
      return listResource.loading;
    },
    get error(): string | null {
      return listResource.error;
    },
    get resolved(): boolean {
      return resolved;
    },
    get configuredProviderIds(): Set<string> {
      return configuredProviderIds;
    },
    get rowsByProviderId(): Map<string, ActiveProviderRow> {
      return rowsByProviderId;
    },
    get chatActiveProviderIds(): Set<string> {
      return activeProviderIdsFor((row) => row.has_chat);
    },
    get sttActiveProviderIds(): Set<string> {
      return activeProviderIdsFor((row) => row.has_stt);
    },
    get ttsActiveProviderIds(): Set<string> {
      return activeProviderIdsFor((row) => row.has_tts);
    },
    get embeddingActiveProviderIds(): Set<string> {
      return activeProviderIdsFor((row) => row.has_embedding);
    },
    get rerankActiveProviderIds(): Set<string> {
      return activeProviderIdsFor((row) => row.has_rerank);
    },
    get decisionActiveProviderIds(): Set<string> {
      return activeProviderIdsFor((row) => row.has_decision);
    },
    load
  };
}

export type ActiveProvidersStore = ReturnType<typeof createActiveProvidersStore>;
