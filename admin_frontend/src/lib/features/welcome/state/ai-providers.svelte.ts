// The wizard's AI providers screen: the providers Hiro may use, kept as Catalog → Providers keeps them (one key per
// provider). The keys the install found in its terminal (its one scan, with the person's yes) are listed to tick (or
// Use all); nothing is scanned here. Add provider is the Catalog page's own dialog, fed here. Continue sends the
// picks, and the core keeps them only once each passed its check, then drops the found keys not picked
// (admin_svelte/routes/setup.py).
import { Action } from '$kit/state/action.svelte';
import { errorMessage } from '$kit/api/client';
import type { AddableProviderRow, CatalogModelRow, CatalogProviderRow, ProviderCheckResult } from '$lib/api/catalog';
import { checkProviderEndpoint } from '$lib/api/catalog';
import { getFoundKeys, saveProviders, type AddedProvider, type FoundKey } from '$lib/api/setup';
import { JOBS, modelsFor } from '../shared/ai-setup';

/** A provider on the screen's list: kept before, its key added here, or found at install (used once ticked). */
export interface ProviderRow {
  id: string;
  name: string;
  source: 'kept' | 'added' | 'found';
  /** The variable the install found its key in ('' = none found). */
  env: string;
  used: boolean;
}

const BLANK: AddedProvider = { provider_id: '', api_key: '', account_id: '', base_url: '' };

export class AiProviders {
  /** The catalog, as the Catalog page reads it: the wizard offers the providers that do one of its jobs. */
  catalogProviders = $state<CatalogProviderRow[]>([]);
  catalogModels = $state<CatalogModelRow[]>([]);

  kept = $state<string[]>([]);
  found = $state<FoundKey[]>([]);
  ticked = $state<Record<string, boolean>>({});
  added = $state<AddedProvider[]>([]);
  /** What a provider's check said is wrong, by provider. */
  errors = $state<Record<string, string>>({});

  readonly loading = new Action();
  readonly checking = new Action();

  // The Add provider dialog's form, as the Catalog page's store holds it.
  addOpen = $state(false);
  addForm = $state<AddedProvider>({ ...BLANK });
  endpointChecking = $state(false);
  endpointResult = $state<ProviderCheckResult | null>(null);

  #name = (id: string) => this.catalogProviders.find((p) => p.id === id)?.display_name ?? id;

  /** Kept ones first (set up before), then the person's own keys, then what the install found that is not either. */
  rows = $derived<ProviderRow[]>([
    ...this.kept.map((id) => ({ id, name: this.#name(id), source: 'kept' as const, env: this.foundEnv(id), used: true })),
    ...this.added
      .filter((a) => !this.kept.includes(a.provider_id))
      .map((a) => ({ id: a.provider_id, name: this.#name(a.provider_id), source: 'added' as const, env: this.foundEnv(a.provider_id), used: true })),
    ...this.found
      .filter((f) => !this.kept.includes(f.provider_id) && !this.added.some((a) => a.provider_id === f.provider_id))
      .map((f) => ({ id: f.provider_id, name: f.name, source: 'found' as const, env: f.env, used: !!this.ticked[f.provider_id] }))
  ]);
  /** The providers in use, in the list's order: the first one that does a job gets it by default. */
  inUse = $derived(this.rows.filter((r) => r.used).map((r) => r.id));
  foundUnused = $derived(this.rows.filter((r) => r.source === 'found' && !r.used));
  /** Something to send to the core: a key added, or a found one ticked. */
  changed = $derived(this.added.length > 0 || this.rows.some((r) => r.source === 'found' && r.used));
  /** The providers that do one of the wizard's jobs (not the plan tools), those with a found key first and saying so. */
  addable = $derived.by<AddableProviderRow[]>(() => {
    const useful = new Set(JOBS.flatMap((job) => modelsFor(job, this.catalogModels).map((m) => m.provider_id)));
    return this.catalogProviders
      .filter((p) => useful.has(p.id) && p.hosting !== 'plan' && !this.added.some((a) => a.provider_id === p.id))
      .sort((a, b) => Number(!!this.foundEnv(b.id)) - Number(!!this.foundEnv(a.id)))
      .map((p) => ({
        id: p.id,
        display_name: this.foundEnv(p.id) ? `${p.display_name} · key found at install` : p.display_name,
        hosting: p.hosting,
        auth_method: p.hosting === 'local' ? 'local_endpoint' : 'api_key',
        default_base_url: p.default_base_url ?? null
      }));
  });
  busy = $derived(this.loading.busy || this.checking.busy);

  /** What the install found, and the providers kept before (a wizard opened again). The catalog is the wizard's. */
  load = async () => {
    await this.loading.run(async () => {
      const answer = await getFoundKeys();
      this.found = answer.found;
      this.kept = answer.kept;
    });
  };

  /** One key per provider today: a key added for a provider whose key was found replaces it. */
  foundEnv = (id: string) => this.found.find((f) => f.provider_id === id)?.env ?? '';
  /** The Add provider dialog's line for the provider picked. */
  replaceNote = (id: string) => {
    if (this.kept.includes(id)) return 'Hiro has a key for it already. The key you add here replaces it.';
    const env = this.foundEnv(id);
    return env ? `A key was found when Hiro was installed (${env}). The key you add here replaces it.` : '';
  };

  tick = (id: string, on: boolean) => {
    this.ticked[id] = on;
    delete this.errors[id];
  };

  useAll = () => {
    for (const f of this.foundUnused) this.ticked[f.id] = true;
  };

  openAdd = () => {
    const first = this.addable[0];
    this.addForm = { ...BLANK, provider_id: first?.id ?? '', base_url: first?.default_base_url ?? '' };
    this.endpointResult = null;
    this.addOpen = true;
  };

  closeAdd = () => {
    this.addOpen = false;
  };

  pickAddProvider = (id: string) => {
    const next = this.addable.find((p) => p.id === id);
    this.addForm = { ...this.addForm, provider_id: id, base_url: next?.default_base_url ?? '' };
    this.endpointResult = null;
  };

  /** The dialog's "Test connection", for a local provider's address: the Catalog page's own probe. */
  testEndpoint = async () => {
    this.endpointChecking = true;
    try {
      this.endpointResult = await checkProviderEndpoint(this.addForm.provider_id, this.addForm.base_url);
    } catch (e) {
      this.endpointResult = { provider_id: this.addForm.provider_id, workspace: '', base_url: this.addForm.base_url, online: false, installed: [], catalog_status: [], error: errorMessage(e) };
    } finally {
      this.endpointChecking = false;
    }
  };

  submitAdd = () => {
    const form = this.addForm;
    if (!form.provider_id) return;
    this.added = [...this.added.filter((a) => a.provider_id !== form.provider_id), { ...form }];
    this.kept = this.kept.filter((id) => id !== form.provider_id); // shown as the person's own key now
    delete this.errors[form.provider_id];
    this.addOpen = false;
  };

  /** Takes the added key out: a key found on this computer for that provider is listed again, unticked. */
  remove = (id: string) => {
    this.added = this.added.filter((a) => a.provider_id !== id);
    this.ticked[id] = false;
    delete this.errors[id];
  };

  /** Sends the picks: each is checked, and all are kept, or none and each row says what is wrong. True when kept. */
  save = async (): Promise<boolean> => {
    this.errors = {};
    if (!this.changed) return this.kept.length > 0;
    const found = this.rows.filter((r) => r.source === 'found' && r.used).map((r) => r.id);
    const answer = await this.checking.run(() => saveProviders(found, $state.snapshot(this.added)));
    if (!answer) return false;
    if (!answer.saved) {
      this.errors = answer.refused;
      return false;
    }
    // Kept now: in the order the core kept them, nothing left to send; the found keys not picked are gone.
    this.kept = [...this.kept, ...answer.kept.filter((id) => !this.kept.includes(id))];
    this.added = [];
    this.ticked = {};
    this.found = [];
    return true;
  };
}
