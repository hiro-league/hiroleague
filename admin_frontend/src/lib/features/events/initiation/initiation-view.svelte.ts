// The initiation system on the Conversation journeys page (Hiro Row 1 - Mind B), read from the core
// (lib/api/mind-events.ts): the days' wakes and memory extraction's runs with their person filter, the one open in
// the side panel, and the owner's note, saved on its record. Each list is a Resource, read again for other days
// and every half minute; neither is read while the feature is switched off.
import { Resource } from '$kit/state/resource.svelte';
import { getMindExtractionRuns, getMindWakes, putMindNote } from '$lib/api/mind-events';
import type { PanelSteps } from '../panel-steps.svelte';
import type { Days } from '../events-model';
import { flowCounts, toRun, toWake, type OwnerNote } from './initiation-model';

const EVERY = 30_000;

export class InitiationView {
  readonly now = Date.now();

  /** @param days the days the page shows
   * @param steps the side panels' steps the owner collapsed, the page's own
   * @param on whether the feature is switched on */
  constructor(
    private readonly days: () => Days,
    readonly steps: PanelSteps,
    private readonly on: () => boolean
  ) {}

  readonly wakesData = new Resource((signal) => (this.on() ? getMindWakes(this.days(), signal) : Promise.resolve(null)), { every: EVERY });
  readonly runsData = new Resource((signal) => (this.on() ? getMindExtractionRuns(this.days(), signal) : Promise.resolve(null)), { every: EVERY });

  readonly dayWakes = $derived((this.wakesData.data?.wakes ?? []).map(toWake));
  readonly dayRuns = $derived((this.runsData.data?.runs ?? []).map(toRun));
  readonly counts = $derived(flowCounts(this.dayWakes, this.dayRuns));

  /** The people the day's wakes and runs are for, for the filter. */
  readonly people = $derived([...new Set([...this.dayWakes, ...this.dayRuns].map((x) => x.person))].sort());
  /** The people picked in the filter; none picked shows everyone. */
  persons = $state<string[]>([]);
  private readonly picked = (person: string) => this.persons.length === 0 || this.persons.includes(person);
  readonly wakes = $derived(this.dayWakes.filter((w) => this.picked(w.person)));
  readonly runs = $derived(this.dayRuns.filter((r) => this.picked(r.person)));

  openId = $state<string | null>(null);
  readonly openWake = $derived(this.dayWakes.find((w) => w.id === this.openId) ?? null);
  readonly openRun = $derived(this.dayRuns.find((r) => r.id === this.openId) ?? null);

  show = (id: string) => {
    this.openId = id;
  };

  /** Keep the owner's note on the wake or the run open in the panel, then read its list again. */
  saveNote = async (note: OwnerNote): Promise<string> => {
    if (note.verdict === null) return '';
    if (this.openWake) {
      await putMindNote('wake', this.openWake.recordId, note.verdict, note.words);
      await this.wakesData.reload();
    } else if (this.openRun) {
      await putMindNote('run', this.openRun.recordId, note.verdict, note.words);
      await this.runsData.reload();
    }
    return 'Saved.';
  };
}
