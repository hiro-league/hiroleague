// mockup
// The Events page's Initiation tab: its two lists (the wakes, memory extraction's runs) with their person filter, the
// one open in the side panel, the panel's steps the owner collapsed, and the owner's note. The notes change the
// page's own copy only; nothing is saved.
import { MOCK_PEOPLE } from '$lib/features/hiro-knows/hiro-knows-mock';
import { mockRuns, mockWakes, type OwnerNote } from './initiation-mock';

export type InitiationList = 'wakes' | 'runs';

export class InitiationView {
  readonly now = Date.now();
  readonly people = MOCK_PEOPLE;
  list = $state<InitiationList>('wakes');
  allWakes = $state(mockWakes(this.now));
  allRuns = $state(mockRuns(this.now));

  /** The people picked in the filter; none picked shows everyone. */
  persons = $state<string[]>([]);
  private readonly picked = (person: string) => this.persons.length === 0 || this.persons.includes(person);
  readonly wakes = $derived(this.allWakes.filter((w) => this.picked(w.person)));
  readonly runs = $derived(this.allRuns.filter((r) => this.picked(r.person)));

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
