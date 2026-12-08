// mockup
// The initiation system on the Events page (Hiro Row 1 - Mind B, phase 1), on mock data: the day's wakes and memory
// extraction's runs with their person filter, the events the wakes' messages are, the one open in the side panel,
// the panel's steps the owner collapsed, and the owner's note. The notes change the page's own copy only; nothing is
// saved.
import { MOCK_PEOPLE } from '$lib/features/hiro-knows/hiro-knows-mock';
import { dayKey, type HeldEvent, type HubEvent } from '../events-model';
import { mockRuns, mockWakes, type OwnerNote } from './initiation-mock';
import { flowCounts, heldEvent, wakeEvent } from './one-flow-mock';

const has = <T,>(x: T | null): x is T => x !== null;

export class InitiationView {
  readonly now = Date.now();
  readonly people = MOCK_PEOPLE;
  allWakes = $state(mockWakes(this.now));
  allRuns = $state(mockRuns(this.now));

  /** @param day the day the page shows, YYYY-MM-DD */
  constructor(private readonly day: () => string) {}
  private readonly onDay = (at: number) => dayKey(new Date(at)) === this.day();

  readonly dayWakes = $derived.by(() => this.allWakes.filter((w) => this.onDay(w.at)));
  readonly dayRuns = $derived.by(() => this.allRuns.filter((r) => this.onDay(r.at)));
  readonly counts = $derived(flowCounts(this.dayWakes, this.dayRuns));
  /** The day's messages Hiro started, as events: with the reminders' events in the Events tab. */
  readonly events = $derived.by((): HubEvent[] => this.allWakes.map(wakeEvent).filter(has).filter((e) => this.onDay(e.at)));
  /** Those the gate holds now. */
  readonly held = $derived.by((): HeldEvent[] => this.allWakes.map(heldEvent).filter(has));

  /** The people picked in the filter; none picked shows everyone. */
  persons = $state<string[]>([]);
  private readonly picked = (person: string) => this.persons.length === 0 || this.persons.includes(person);
  readonly wakes = $derived(this.dayWakes.filter((w) => this.picked(w.person)));
  readonly runs = $derived(this.dayRuns.filter((r) => this.picked(r.person)));

  openId = $state<string | null>(null);
  readonly openWake = $derived(this.allWakes.find((w) => w.id === this.openId) ?? null);
  readonly openRun = $derived(this.allRuns.find((r) => r.id === this.openId) ?? null);

  /** The panel's steps the owner collapsed, by step; they stay collapsed from one wake or run to the next. */
  collapsed = $state<Record<string, boolean>>({});
  toggleStep = (step: string) => {
    this.collapsed[step] = !this.collapsed[step];
  };

  show = (id: string) => {
    this.openId = id;
  };

  /** Keep the owner's note on the wake or the run open in the panel. */
  saveNote = (note: OwnerNote) => {
    const target = this.openWake ?? this.openRun;
    if (target) target.note = note;
  };
}
