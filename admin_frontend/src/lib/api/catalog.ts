import { apiRequest } from './client';

/** Preset voice id for a provider's bundled TTS API (matches catalog.yaml tts_voices). */
export type CatalogTtsVoiceRow = {
  id: string;
  display_name?: string | null;
  description?: string | null;
};

/** Editorial free-tier / trial note for a catalog provider (matches catalog.yaml free_offers). */
export type CatalogProviderFreeOffer = {
  label: string;
  summary: string;
  /** ISO YYYY-MM-DD — when this offer note was last verified. */
  updated_at: string;
  details?: string | null;
  details_url?: string | null;
};

export type CatalogProviderRow = {
  id: string;
  display_name: string;
  hosting: 'cloud' | 'local' | string;
  credential_env_keys?: string[];
  docs_url?: string | null;
  default_base_url?: string | null;
  recommended_models?: Record<string, string>;
  /** Curated presets for vendor TTS; empty when provider has no integrated speech API in Hiro. */
  tts_voices?: CatalogTtsVoiceRow[];
  /** Editorial trial / free-tier notes shown in admin provider tables. */
  free_offers?: CatalogProviderFreeOffer[];
  metadata_updated_at?: string | null;
  notes?: string | null;
};

export type CatalogModelRow = {
  id: string;
  provider_id: string;
  display_name: string;
  model_kind: 'chat' | 'tts' | 'stt' | 'embedding' | 'image_gen' | string;
  /** Additional Hiro purposes beyond ``model_kind`` (e.g. chat row also valid for STT). */
  extra_kinds?: string[];
  model_class?: string | null;
  hosting?: 'cloud' | 'local' | string | null;
  context_window?: number | null;
  modalities?: string[];
  features?: string[];
  tags?: string[];
  pricing?: Record<string, unknown> | null;
  /** Vendor model/API launch date (ISO YYYY-MM-DD) from bundled catalog.yaml. */
  released_at?: string | null;
  deprecated_since?: string | null;
  replacement_id?: string | null;
  notes?: string | null;
  /** "catalog" (default) or "local" — local in-process models merged into the browse. */
  source?: 'catalog' | 'local';
  /** Local rows only: per-workspace download status (availability axis = downloaded). */
  downloaded?: boolean;
  size_label?: string | null;
  languages?: string | null;
  /** Local rows only: free to run (no per-token cost) → pricing shows a Free indicator. */
  free?: boolean;
  /** Local rows only: where/how to make it available when not downloaded (kind-specific). */
  manage_hint?: string | null;
};

export type CatalogModelsResponse = {
  catalog_version: string;
  models: CatalogModelRow[];
};

export type ActiveProviderRow = {
  provider_id: string;
  display_name: string;
  hosting: 'cloud' | 'local' | string;
  auth_method: string;
  available_model_count: number;
  has_chat: boolean;
  has_tts: boolean;
  has_stt: boolean;
  has_embedding: boolean;
  has_rerank: boolean;
  has_decision: boolean;
  has_image_gen: boolean;
  /** What is known of its key: its provider took it lately, refused it, or it is only saved ('' = it has no key). */
  key_status: 'works' | 'saved' | 'refused' | '';
  /** When its provider last took the key or refused it. */
  key_checked_at: string | null;
  /** The last four characters of its key, to tell which one it is ('' = no key, or one too short to show any of). */
  key_ending: string;
};

/** What a provider said of a key: `unclear` = it couldn't be asked, `unchecked` = nobody asked it. */
export type KeyState = 'works' | 'refused' | 'unclear' | 'unchecked';

/** What became of a key: kept or not, and what its provider said of it, in words. */
export type KeyKept = { provider_id: string; stored: boolean; key: KeyState; words: string };

/** A key the server's environment holds for a provider not connected yet: the variable's name, never the key. */
export type EnvKeyRow = { provider_id: string; display_name: string; env: string };

export type AddableProviderRow = {
  id: string;
  display_name: string;
  hosting: 'cloud' | 'local' | string;
  /** "api_key" (cloud) or "local_endpoint" (local) — selects which add-dialog form to render. */
  auth_method: 'api_key' | 'local_endpoint' | string;
  /** Local providers: suggested endpoint prefilled in the dialog (e.g. http://localhost:11434). */
  default_base_url?: string | null;
  /** Cloudflare-style: the add dialog must also collect the (non-secret) account id. */
  requires_account_id?: boolean;
};

export type CatalogReloadData = {
  catalog_version: string;
  provider_count: number;
  model_count: number;
};

export type CatalogModelFilters = {
  provider_id?: string;
  model_kind?: string;
  model_class?: string;
  hosting?: string;
};

function queryString(params: Record<string, string | undefined>) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value && value.trim()) {
      query.set(key, value);
    }
  }
  const text = query.toString();
  return text ? `?${text}` : '';
}

export async function listCatalogProviders(hosting?: string): Promise<CatalogProviderRow[]> {
  return apiRequest<CatalogProviderRow[]>(`/catalog/providers${queryString({ hosting })}`);
}

export async function listCatalogModels(
  filters: CatalogModelFilters = {}
): Promise<CatalogModelsResponse> {
  return apiRequest<CatalogModelsResponse>(`/catalog/models${queryString(filters)}`);
}

export async function reloadModelCatalog(): Promise<CatalogReloadData> {
  return apiRequest<CatalogReloadData>('/catalog/reload', { method: 'POST' });
}

/** Local in-process models, mapped into CatalogModelRow shape for the browse. */
export type LocalModelApiRow = {
  id: string;
  provider_id: string;
  display_name: string;
  model_kind: string;
  hosting: string;
  backend: string;
  size_label: string;
  languages: string;
  description: string;
  context_window: number | null;
  modalities: string[];
  features: string[];
  free: boolean;
  downloaded: boolean;
  manage_hint: string;
  source: string;
};

export async function listLocalCatalogModels(modelKind?: string): Promise<CatalogModelRow[]> {
  const payload = await apiRequest<{ models: LocalModelApiRow[] }>(
    `/catalog/local-models${queryString({ model_kind: modelKind })}`
  );
  return (payload.models ?? []).map((m) => ({
    id: m.id,
    provider_id: m.provider_id,
    display_name: m.display_name,
    model_kind: m.model_kind,
    hosting: m.hosting,
    model_class: m.backend,
    context_window: m.context_window,
    modalities: m.modalities,
    features: m.features,
    notes: m.description,
    pricing: null,
    source: 'local',
    free: m.free,
    downloaded: m.downloaded,
    size_label: m.size_label,
    languages: m.languages,
    manage_hint: m.manage_hint
  }));
}

export async function listActiveProviders(): Promise<ActiveProviderRow[]> {
  return apiRequest<ActiveProviderRow[]>('/providers');
}

export async function listAddableProviders(): Promise<AddableProviderRow[]> {
  return apiRequest<AddableProviderRow[]>('/providers/addable');
}

/** Adds a provider's key, or replaces the one it has. Its provider is asked first: a key it refuses, or (with `check`)
 * can't be asked about, isn't kept. */
export async function addProviderApiKey(providerId: string, apiKey: string, accountId?: string, check = true) {
  return apiRequest<KeyKept>('/providers', {
    method: 'POST',
    body: {
      provider_id: providerId,
      api_key: apiKey,
      account_id: accountId?.trim() ? accountId.trim() : null,
      check
    },
    timeoutMs: 40_000
  });
}

export async function setLocalEndpoint(providerId: string, baseUrl: string) {
  return apiRequest<null>('/providers/local', {
    method: 'POST',
    body: {
      provider_id: providerId,
      base_url: baseUrl.trim()
    }
  });
}

/** One cataloged model for a local provider and whether it is pulled on the server. */
export type CatalogModelPullStatus = {
  id: string;
  name: string;
  pulled: boolean;
  /** Set only when not pulled: the exact command to fetch it (e.g. `ollama pull gemma4:26b`). */
  pull_cmd?: string | null;
};

/** Reachability + installed-model reconciliation for a local provider endpoint. */
export type ProviderCheckResult = {
  provider_id: string;
  workspace: string;
  base_url: string;
  online: boolean;
  latency_ms?: number | null;
  installed: string[];
  catalog_status: CatalogModelPullStatus[];
  error?: string | null;
};

/** Probe a local provider endpoint. Pass baseUrl to test a candidate before saving. */
export async function checkProviderEndpoint(
  providerId: string,
  baseUrl?: string
): Promise<ProviderCheckResult> {
  return apiRequest<ProviderCheckResult>('/providers/check', {
    method: 'POST',
    body: {
      provider_id: providerId,
      base_url: baseUrl?.trim() ? baseUrl.trim() : null
    }
  });
}

/** Ask a provider whether the key saved for it still works. */
export async function checkProviderKey(providerId: string): Promise<Omit<KeyKept, 'stored'>> {
  return apiRequest(`/providers/${encodeURIComponent(providerId)}/check-key`, { method: 'POST', timeoutMs: 40_000 });
}

export async function listEnvKeys(): Promise<EnvKeyRow[]> {
  return apiRequest<EnvKeyRow[]>('/providers/env-keys');
}

/** Adds the picked providers' keys from the server's environment; answers what became of each. */
export async function addEnvKeys(providerIds: string[], check = true): Promise<KeyKept[]> {
  return apiRequest<KeyKept[]>('/providers/env-keys', {
    method: 'POST',
    body: { provider_ids: providerIds, check },
    timeoutMs: 90_000
  });
}

export async function removeProvider(providerId: string): Promise<boolean> {
  return apiRequest<boolean>(`/providers/${encodeURIComponent(providerId)}`, {
    method: 'DELETE'
  });
}
