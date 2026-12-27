// The welcome wizard (Onboarding, phase 4): the first open, from the install's one link. Its screens, in order: about
// you (the owner item's fields, made from the link), the AI providers you use (Catalog → Providers' own scan and Add
// provider dialog), the model for each thing Hiro does (Settings' own provider-and-model picker), say hi. Then the
// dashboard, whose Getting started list holds what is left. It holds no rule of an item: it draws what the items say
// and shows what a save answers.
import { Action } from '$kit/state/action.svelte';
import { listCatalogModels, listCatalogProviders } from '$lib/api/catalog';
import {
  checkLink,
  fillItem,
  getModelPicks,
  getSetup,
  getWhatsNew,
  makeOwner,
  markWhatsNewSeen,
  saveModelPicks,
  type LinkState,
  type ModelPicks,
  type ReleaseNotes,
  type SetupItem,
  type SetupValues
} from '$lib/api/setup';
import { asked, signInFrom, valueOf } from '$lib/features/setup/fields';
import { adminSession } from '$lib/runtime/admin-session.svelte';
import { picksReady, type JobKey, type Picks } from '../shared/ai-setup';
import { AiProviders } from './ai-providers.svelte';
import { HelloHiro } from './hello-hiro.svelte';
import { newCoreItems } from '../shared/core-upgrade';

export type WizardAt = 'owner' | 'providers' | 'models' | 'hi' | 'whatsnew' | 'new-item';
/** What the page shows before the steps: checking, a link that can't be used (no code, used, an owner exists), or
 * nothing left to set up. */
export type Opening = 'checking' | 'none' | LinkState | 'done';

/** The core's own items, as the setup list names their source (tools/setup_items.py). */
const CORE_SOURCE = 'hiroleague';

/** A second typing of a secret: its refusal's field. */
export const againKey = (key: string) => `${key}__again`;

export class WelcomeWizard {
  opening = $state<Opening>('checking');
  /** The owner item, as a good link answers it. */
  owner = $state<SetupItem | null>(null);
  at = $state<WizardAt>('owner');
  #code = '';
  /** What was typed for the owner item, by field. */
  values = $state<SetupValues>({});
  /** A secret typed a second time, by field. */
  again = $state<SetupValues>({});
  /** The last save's refusal: the field at fault and what to fix. */
  refusal = $state<{ field: string; fix: string } | null>(null);
  /** The owner's sign-in name follows their name until they change it themselves. */
  signInOwn = $state(false);

  readonly providers = new AiProviders();
  /** The model picked for each thing Hiro does (null = none, off for now). */
  picks = $state<Picks>({ chat: null, memory: null, listen: null });
  memoryLocked = $state(false);
  /** The voice picked ('' = off for now), and those there are to pick from. */
  voice = $state('');
  voices = $state<ModelPicks['voices']>([]);
  /** What the models' save set, in the core's words. */
  said = $state('');
  readonly hello = new HelloHiro();
  /** After a core upgrade that adds a needed item of its own: what's new (unseen notes), then each new item. */
  upgrade = $state<{ version: string; notes: ReleaseNotes[]; items: SetupItem[] } | null>(null);
  /** The new item asked now. */
  itemAt = $state(0);

  readonly opener = new Action();
  readonly filling = new Action();
  readonly picking = new Action();
  readonly saving = new Action();

  steps = $derived(this.upgrade ? [
    ...(this.upgrade.notes.length ? [{ id: 'whatsnew', label: "What's new" }] : []),
    ...this.upgrade.items.map((i) => ({ id: `item:${i.id}`, label: i.title }))
  ] : [
    { id: 'owner', label: this.owner?.title ?? 'About you' },
    { id: 'providers', label: 'AI providers' },
    { id: 'models', label: 'Models' },
    { id: 'hi', label: 'Say hi to Hiro' }
  ]);
  stepIndex = $derived(
    this.at === 'new-item' && this.upgrade ? this.steps.findIndex((s) => s.id === `item:${this.newItem?.id}`) : this.steps.findIndex((s) => s.id === this.at)
  );
  newItem = $derived(this.upgrade?.items[this.itemAt] ?? null);
  ownerName = $derived((this.values.name ?? '').trim() || adminSession.person?.name || '');
  signIn = $derived(this.signInOwn ? (this.values.sign_in ?? '') : signInFrom(this.ownerName));
  memoryOff = $derived(!this.picks.memory);
  activeProviderIds = $derived(new Set(this.providers.kept));
  canSaveModels = $derived(picksReady(this.picks, this.providers.kept, this.providers.catalogModels));

  /** Opens the page: a signed-in owner with setup left goes on where it stands; else the link's code (after #, so no
   * address or log holds it) is checked, and opening spends nothing. */
  open = async (code: string) => {
    this.#code = code;
    await this.opener.run(async () => {
      await adminSession.check();
      if (adminSession.state === 'signed-in' && adminSession.owner) {
        if (adminSession.setupLeft === 0) {
          this.opening = 'done';
          return;
        }
        if (await this.#toNewItems()) return;
        await this.#toProviders();
        this.opening = 'good';
        return;
      }
      if (!code) {
        this.opening = 'none';
        return;
      }
      const checked = await checkLink(code);
      this.owner = checked.item;
      this.opening = checked.state;
    });
  };

  /** After a core upgrade: its unseen notes, then its new needed items. False while the first open isn't done. */
  async #toNewItems(): Promise<boolean> {
    const list = await getSetup();
    const fresh = newCoreItems(list.sources.find((s) => s.name === CORE_SOURCE)?.items ?? []);
    if (!fresh?.length) return false;
    const news = await getWhatsNew();
    this.upgrade = { version: news.version, notes: news.notes, items: fresh };
    this.itemAt = 0;
    this.at = news.notes.length ? 'whatsnew' : 'new-item';
    this.opening = 'good';
    return true;
  }

  /** What's new was read: it shows no more, here or on the dashboard. */
  readNews = async () => {
    const version = this.upgrade?.version;
    if (!version) return;
    await this.filling.run(async () => {
      await markWhatsNewSeen(version);
      this.at = 'new-item';
    });
  };

  async #toProviders() {
    const [providers, models] = await Promise.all([listCatalogProviders(), listCatalogModels()]);
    this.providers.catalogProviders = providers;
    this.providers.catalogModels = models.models;
    await this.providers.load();
    this.at = 'providers';
  }

  set = (key: string, value: string) => {
    this.values[key] = value;
    if (this.refusal?.field === key || this.refusal?.field === againKey(key)) this.refusal = null;
  };

  setAgain = (key: string, value: string) => {
    this.again[key] = value;
    if (this.refusal?.field === againKey(key)) this.refusal = null;
  };

  errorOf = (key: string) => (this.refusal?.field === key ? this.refusal.fix : '');

  /** Whether a field of the owner item is asked now. */
  asks = (key: string) => {
    const field = this.owner?.fields.find((f) => f.key === key);
    return !!field && asked(field, this.values);
  };

  /** Every required field that is asked has a value (a secret typed twice, both times): the button is on. */
  canFill = $derived.by(() => {
    const item = this.owner;
    if (!item) return false;
    const values = this.#valuesOf(item);
    return item.fields.every((f) => {
      if (!this.asks(f.key) || !f.required) return true;
      return !!values[f.key]?.trim() && (!f.confirm || !!this.again[f.key]);
    });
  });

  #valuesOf(item: SetupItem): SetupValues {
    const values: SetupValues = {};
    for (const f of item.fields) {
      if (!this.asks(f.key)) continue;
      values[f.key] = f.options.length ? valueOf(f, this.values) : (this.values[f.key] ?? '');
    }
    values.sign_in = this.signIn;
    return values;
  }

  /** About you: the link makes the owner and signs them in; refused, the field says what to fix. */
  fill = async () => {
    const item = this.owner;
    if (!item) return;
    this.refusal = null;
    const values = this.#valuesOf(item);
    // A secret typed twice must be the same both times: said here, before anything is sent.
    const differs = item.fields.find((f) => f.confirm && values[f.key] !== (this.again[f.key] ?? ''));
    if (differs) {
      this.refusal = { field: againKey(differs.key), fix: "The two don't match. Type the same password in both." };
      return;
    }
    await this.filling.run(async () => {
      const saved = await makeOwner(this.#code, { name: values.name ?? '', sign_in: values.sign_in ?? '', password: values.password ?? '' });
      if (!saved.saved) {
        this.refusal = { field: saved.field, fix: saved.fix };
        // The sign-in name is at fault: it shows, so it can be changed.
        if (saved.field === 'sign_in') this.changeSignIn();
        return;
      }
      await adminSession.check(); // signed in now, with the session the link's answer set
      await this.#toProviders();
    });
  };

  changeSignIn = () => {
    if (this.signInOwn) return;
    this.values.sign_in = signInFrom(this.ownerName);
    this.signInOwn = true;
  };

  /** AI providers: kept once each passed its check; then the models the core picks from them. */
  toModels = async () => {
    if (!(await this.providers.save())) return;
    await this.picking.run(async () => {
      const picks = await getModelPicks();
      this.picks = { chat: picks.chat, memory: picks.memory, listen: picks.listen };
      this.memoryLocked = picks.memory_locked;
      this.voice = picks.voice ?? '';
      this.voices = picks.voices;
      this.at = 'models';
    });
  };

  /** A new item of the core, checked and saved as every core item is; then the next, or the dashboard. A refusal
   * shows under its field. */
  saveNewItem = async () => {
    const item = this.newItem;
    if (!item) return;
    this.refusal = null;
    const values: SetupValues = {};
    for (const f of item.fields) values[f.key] = f.options.length ? valueOf(f, this.values) : (this.values[f.key] ?? '');
    await this.filling.run(async () => {
      const filled = await fillItem('', item.id, values);
      if (!filled.saved) {
        this.refusal = { field: filled.field, fix: filled.fix };
        return;
      }
      this.values = {};
      if (this.itemAt + 1 < (this.upgrade?.items.length ?? 0)) {
        this.itemAt += 1;
        return;
      }
      await adminSession.check(); // nothing needed left: the admin opens past the wizard
      this.opening = 'done';
    });
  };

  back = () => {
    this.at = 'providers';
  };

  pick = (job: JobKey, model: string | null) => {
    this.picks[job] = model;
  };

  /** Models: saved, with what was set in the core's words. */
  saveModels = async () => {
    const chat = this.picks.chat;
    if (!chat) return;
    const said = await this.saving.run(() =>
      saveModelPicks({ chat, memory: this.picks.memory, listen: this.picks.listen, voice: this.voice || null })
    );
    if (!said) return;
    this.said = said.said;
    await adminSession.check(); // nothing needed left: the admin opens past the wizard
    this.at = 'hi';
  };
}
