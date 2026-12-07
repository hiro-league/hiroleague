// mockup
// The Events page's Initiation tab: its two lists (the wakes, memory extraction's runs), the one open in the side
// panel, and the owner's note on it. The notes change the page's own copy only; nothing is saved.
import { mockRuns, mockWakes, type OwnerNote } from './initiation-mock';

export type InitiationList = 'wakes' | 'runs';

export class InitiationView {
  readonly now = Date.now();
  list = $state<InitiationList>('wakes');
  wakes = $state(mockWakes(this.now));
  runs = $state(mockRuns(this.now));

  openId = $state<string | null>(null);
  readonly openWake = $derived(this.wakes.find((w) => w.id === this.openId) ?? null);
  readonly openRun = $derived(this.runs.find((r) => r.id === this.openId) ?? null);

  show = (id: string) => {
    this.openId = id;
  };

  /** Keep the owner's note on the wake or the run open in the panel. */
  saveNote = (note: OwnerNote) => {
    const target = this.openWake ?? this.openRun;
    if (target) target.note = note;
  };
}
