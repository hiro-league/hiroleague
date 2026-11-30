// An app's upgrade sheet (Onboarding, phase 6): what's new (the releases since the installed one, from the package),
// the upgrade's own steps (the core's job, followed to its end), then what the new version adds: its new asks to
// approve and its needed settings not done, each marked New, through the setup sheet's own controller. Then the app
// opens. A step with nothing isn't shown.
import { errorMessage } from '$kit/api/client';
import { repeat } from '$kit/state/poll.svelte';
import { getUpgrade, startUpgrade, type ExtensionRow, type PackageOffer, type UpgradeState } from '$lib/api/extensions';
import { newItems, upgradeSteps, type UpgradeStepId } from '../shared/app-upgrade';
import { AppSetup } from './app-setup.svelte';

const FOLLOW_MS = 1500;
// The new version signs in to the core again after its health answers: asked what it needs until it answers
const SETTLE_MS = 2000;
const SETTLE_TRIES = 15;

export class AppUpgrade {
  readonly offer: PackageOffer;
  readonly setup: AppSetup;
  /** The core's job: running, then where it ended. */
  state = $state<UpgradeState | null>(null);
  error = $state('');
  at = $state<UpgradeStepId>('upgrade');
  /** The new version runs; asking it what it adds. */
  settling = $state(false);
  /** Learnt once the new version answers: what it asks for more, and how many needed items it adds. */
  asks = $state(false);
  fresh = $state(0);
  /** The sheet is done: the app opens. */
  finished = $state(false);
  readonly #row: () => ExtensionRow;
  readonly #step: () => string;
  readonly #ended: () => Promise<void>;
  #stop: (() => void) | null = null;

  /** `step` is the install's step while it upgrades (the list's); `ended` reads the list again once it ends. */
  constructor(
    row: () => ExtensionRow,
    offer: PackageOffer,
    step: () => string,
    ended: () => Promise<void>,
    changed: () => Promise<void>
  ) {
    this.#row = row;
    this.#step = step;
    this.#ended = ended;
    this.offer = offer;
    this.at = offer.notes.length ? 'new' : 'upgrade';
    this.setup = new AppSetup(row, changed);
  }

  get row() {
    return this.#row();
  }

  get notes() {
    return this.offer.notes;
  }

  steps = $derived.by(() => upgradeSteps({ notes: this.offer.notes.length > 0, asks: this.asks, settings: this.fresh > 0 }));
  stepIndex = $derived(this.steps.findIndex((s) => s.id === this.at));
  running = $derived(!!this.state?.running);
  /** The core's step reached while it runs; every one once it ended upgraded; -1 before, or once it ended another
   * way (its words say where it stopped). */
  reached = $derived.by(() => {
    const steps = this.state?.steps ?? [];
    if (!this.state) return -1;
    if (!this.state.running) return this.state.outcome === 'upgraded' ? steps.length : -1;
    return Math.max(0, steps.indexOf(this.#step()));
  });

  /** Start the upgrade, then follow it to its end. */
  run = async () => {
    this.at = 'upgrade';
    this.error = '';
    try {
      this.state = await startUpgrade(this.offer.key, this.offer.file);
    } catch (e) {
      this.error = errorMessage(e);
      return;
    }
    this.#stop = repeat(() => this.#follow(), FOLLOW_MS);
  };

  async #follow() {
    try {
      this.state = await getUpgrade(this.offer.key);
    } catch (e) {
      this.error = errorMessage(e);
    }
    if (!this.state || this.state.running) return;
    this.dispose();
    await this.#ended();
    if (this.state.outcome === 'upgraded') await this.#settle();
  }

  /** The new version runs: ask it what it needs (until it answers) and what it asks for more. */
  async #settle() {
    this.settling = true;
    for (let i = 0; i < SETTLE_TRIES; i++) {
      await this.setup.setup.reload();
      if (this.setup.source && !this.setup.source.error) break;
      await new Promise((r) => setTimeout(r, SETTLE_MS));
    }
    await this.setup.approval.reload();
    const fresh = newItems(this.setup.source?.items ?? []);
    this.setup.only = fresh;
    this.fresh = fresh.size;
    this.asks = this.setup.approval.waits;
    this.settling = false;
  }

  /** On to the next step, or the end. */
  next = () => {
    const after = this.steps[this.stepIndex + 1];
    if (after) this.at = after.id;
    else this.finished = true;
  };

  approve = async () => {
    await this.setup.approval.approve();
    if (!this.setup.approval.saving.error) this.next();
  };

  /** The new items, checked and saved by the app; all saved, the app opens. A refusal stays under its field. */
  save = async () => {
    await this.setup.checkAndSave();
    if (!this.setup.saving.error && !Object.keys(this.setup.errors).length) this.finished = true;
  };

  dispose = () => {
    this.#stop?.();
    this.#stop = null;
  };
}
