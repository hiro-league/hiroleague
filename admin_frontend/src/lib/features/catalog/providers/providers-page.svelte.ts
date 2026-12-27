// The Providers tabs: their rows, what they show and how it is sorted, and the two dialogs of this page (a cloud
// provider's key, and the keys in the server's environment). What a person types lives here, apart from the lists that
// reload by themselves. A key is never kept past its dialog.
import {
  addEnvKeys,
  addProviderApiKey,
  checkProviderKey,
  listAddableProviders,
  listEnvKeys,
  removeProvider,
  type EnvKeyRow,
  type KeyKept
} from '$lib/api/catalog';
import { Action } from '$kit/state/action.svelte';
import { Resource } from '$kit/state/resource.svelte';
import { ask } from '$kit/ui/confirm.svelte';
import { Sorter } from '$kit/ui/sort.svelte';
import type { AiController } from '../ai/ai-controller.svelte';
import type { CatalogController } from '../state/catalog-controller.svelte';
import { inUse, providerRows, type ProviderRow, type ProviderTab } from './provider-rows';

export class ProvidersPage {
  show = $state<'connected' | 'all'>('connected');
  readonly sorter = new Sorter<ProviderRow>(
    { provider: (r) => r.name, models: (r) => r.models, updated: (r) => r.updatedAt },
    'provider'
  );
  readonly rows: ProviderRow[];
  readonly #catalog: CatalogController;
  readonly #ai: AiController;

  constructor(catalog: CatalogController, ai: AiController) {
    this.#catalog = catalog;
    this.#ai = ai;
    this.rows = $derived(
      providerRows({
        providers: catalog.allProviders,
        active: catalog.activeProvidersStore.rowsByProviderId,
        stats: catalog.catalogModelStatsByProvider,
        modelNames: catalog.catalogModelDisplayNames,
        servers: ai.servers,
        serversError: ai.serversError,
        plans: ai.plans,
        plansError: ai.plansError,
        planUpdates: ai.planUpdates,
        used: (id) => ai.profilesOnProvider(id).length > 0
      })
    );
  }

  of = (tab: ProviderTab): ProviderRow[] => this.rows.filter((r) => r.tab === tab);
  shown = (tab: ProviderTab): ProviderRow[] =>
    this.sorter.apply(this.of(tab).filter((r) => this.show === 'all' || inUse(r)));
  failing = (tab: ProviderTab): boolean => this.rows.some((r) => r.tab === tab && r.failing);

  // ── a cloud provider's dialog ─────────────────────────────────────────
  /** Which need an account id beside the key. */
  readonly #addable = new Resource(listAddableProviders);
  dialogOpen = $state(false);
  dialogId = $state('');
  /** Opened from Add provider: the provider is picked in the dialog. */
  picking = $state(false);
  /** The key's box is open: adding one, or replacing the one it has. */
  entering = $state(false);
  apiKey = $state('');
  accountId = $state('');
  /** The provider couldn't be asked about the key, in words: it may be saved without its check. */
  unclear = $state('');
  readonly work = new Action();

  readonly dialogRow = $derived.by(() => this.rows.find((r) => r.id === this.dialogId));
  readonly dialogKey = $derived.by(() => this.#catalog.activeProvidersStore.rowsByProviderId.get(this.dialogId));
  readonly dialogCatalog = $derived.by(() => this.#catalog.allProviders.find((p) => p.id === this.dialogId));
  /** What Add provider lists: every one with a key, those that have theirs too, so it can be seen and replaced. */
  readonly choices = $derived.by(() =>
    this.of('cloud')
      .toSorted((a, b) => a.name.localeCompare(b.name))
      .map((r) => ({ value: r.id, label: r.connected ? `${r.name} · ${r.status.words}` : r.name }))
  );
  readonly needsAccount = $derived.by(
    () => !this.dialogKey && !!this.#addable.data?.find((p) => p.id === this.dialogId)?.requires_account_id
  );
  readonly canSave = $derived(!!this.dialogId && !!this.apiKey.trim() && (!this.needsAccount || !!this.accountId.trim()));

  open = (row: ProviderRow) => {
    if (row.dialog === 'key') this.#openKey(row.id, false);
    else if (row.dialog) this.#ai.openProviderDialog(row.id);
  };

  add = () => {
    const names = this.of('cloud').toSorted((a, b) => a.name.localeCompare(b.name));
    const first = names.find((r) => !r.connected) ?? names[0];
    if (first) this.#openKey(first.id, true);
  };

  pick = (id: string) => {
    this.dialogId = id;
    this.entering = !this.dialogKey;
    this.#forget();
  };

  #openKey(id: string, picking: boolean) {
    this.dialogId = id;
    this.picking = picking;
    this.entering = !this.dialogKey;
    this.#forget();
    this.dialogOpen = true;
  }

  #forget() {
    this.apiKey = this.accountId = this.unclear = '';
    this.work.clear();
  }

  close = () => {
    if (this.work.busy) return;
    this.dialogOpen = false;
    this.#forget();
  };

  replace = () => {
    this.#forget();
    this.entering = true;
  };

  keepOld = () => {
    this.#forget();
    this.entering = false;
  };

  /** Another key was typed: what was said of the last one is gone. */
  typed = () => {
    this.unclear = '';
    this.work.clear();
  };

  /** Its provider is asked about the key first. One it refuses is never saved, and the key it had stays. */
  save = (check = true) =>
    this.work.run(async () => {
      this.unclear = '';
      const answer = await addProviderApiKey(this.dialogId, this.apiKey.trim(), this.accountId, check);
      if (!answer.stored) {
        if (answer.key !== 'unclear') throw new Error(answer.words);
        this.unclear = answer.words;
        return;
      }
      await this.#changed();
      this.dialogOpen = false;
      this.apiKey = this.accountId = '';
    });

  check = () =>
    this.work.run(async () => {
      const answer = await checkProviderKey(this.dialogId);
      await this.#changed();
      if (answer.key !== 'works') throw new Error(answer.words);
      return 'The key works';
    });

  remove = async () => {
    const row = this.dialogRow;
    if (!row) return;
    const yes = await ask({
      title: `Remove ${row.name}?`,
      description: 'Its key is deleted, and its models stop working until it is added again.',
      action: 'Remove',
      danger: true
    });
    if (!yes) return;
    await this.work.run(async () => {
      await removeProvider(row.id);
      await this.#changed();
      this.dialogOpen = false;
    });
  };

  async #changed() {
    await Promise.all([this.#catalog.activeProvidersStore.load({ silent: true }), this.#addable.reload()]);
  }

  // ── the keys in the server's environment ──────────────────────────────
  envOpen = $state(false);
  envKeys = $state<EnvKeyRow[] | null>(null);
  envPicked = $state<string[]>([]);
  /** What became of each key that wasn't saved. */
  envAnswers = $state<Record<string, KeyKept>>({});
  readonly envWork = new Action();
  /** Not saved because their provider couldn't be asked: they may be added without the check. */
  readonly envUnclear = $derived.by(() => this.envPicked.filter((id) => this.envAnswers[id]?.key === 'unclear'));

  scan = () => {
    this.envOpen = true;
    this.envKeys = null;
    this.envPicked = [];
    this.envAnswers = {};
    return this.envWork.run(async () => {
      this.envKeys = await listEnvKeys();
      this.envPicked = this.envKeys.map((k) => k.provider_id);
    });
  };

  closeEnv = () => {
    if (!this.envWork.busy) this.envOpen = false;
  };

  pickEnv = (id: string, on: boolean) => {
    this.envPicked = on ? [...this.envPicked, id] : this.envPicked.filter((x) => x !== id);
  };

  addEnv = (ids: string[], check = true) =>
    this.envWork.run(async () => {
      const answers = await addEnvKeys(ids, check);
      await this.#changed();
      const left = answers.filter((a) => !a.stored);
      if (!left.length) {
        this.envOpen = false;
        return;
      }
      const kept = new Set(answers.filter((a) => a.stored).map((a) => a.provider_id));
      this.envKeys = (this.envKeys ?? []).filter((k) => !kept.has(k.provider_id));
      this.envAnswers = { ...this.envAnswers, ...Object.fromEntries(left.map((a) => [a.provider_id, a])) };
      // A refused key isn't tried again by the same press
      this.envPicked = this.envPicked.filter((id) => !kept.has(id) && this.envAnswers[id]?.key !== 'refused');
    });
}
