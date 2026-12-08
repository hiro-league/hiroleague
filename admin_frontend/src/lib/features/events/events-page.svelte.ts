// The Events page: one of the house's days of what Hiro's parts did, read from the core (lib/api/mind-events.ts):
// the day picked, the tab in view, the events' filters, the part picked in the flow, and the event open in the side
// panel. Each tab's list is a Resource, read again for another day and every half minute.
import { Resource } from '$kit/state/resource.svelte';
import { PanelSteps } from './panel-steps.svelte';
import { getMindEvents, getMindHeld, getMindLooks, getMindWakeUps } from '$lib/api/mind-events';
import {
  dayKey,
  filterEvents,
  partCounts,
  shiftDay,
  toHeldEvent,
  toHubEvent,
  toLookRound,
  toWakeup,
  type EventFilters,
  type HubEvent,
  type PartKey
} from './events-model';

// wakes, runs: the Mind B mockup (Hiro Row 1 - Mind B, phase 1)
export type EventsTab = 'events' | 'held' | 'wakeups' | 'looks' | 'wakes' | 'runs';

/** How often the lists are read again: nothing tells the page when a part works. */
const EVERY = 30_000;

export class EventsPage {
  readonly now = Date.now();
  readonly today = dayKey(new Date(this.now));
  /** The day shown, YYYY-MM-DD. */
  day = $state(this.today);

  readonly eventsData = new Resource((signal) => getMindEvents(this.day, signal), { every: EVERY });
  readonly heldData = new Resource((signal) => getMindHeld(signal), { every: EVERY });
  readonly wakeupsData = new Resource((signal) => getMindWakeUps(this.day, signal), { every: EVERY });
  readonly looksData = new Resource((signal) => getMindLooks(this.day, signal), { every: EVERY });

  readonly allEvents = $derived((this.eventsData.data?.events ?? []).map(toHubEvent));
  readonly held = $derived((this.heldData.data?.held ?? []).map(toHeldEvent));
  readonly wakeups = $derived((this.wakeupsData.data?.wake_ups ?? []).map(toWakeup));
  readonly rounds = $derived((this.looksData.data?.rounds ?? []).map(toLookRound));
  readonly counts = $derived(partCounts(this.allEvents, this.wakeups, this.rounds));

  tab = $state<EventsTab>('events');
  filters = $state<EventFilters>({ kinds: [], verdicts: [], part: null, query: '' });
  readonly events = $derived(filterEvents(this.allEvents, this.filters));

  /** The event open in the side panel: one of the day's, or one the gate holds. */
  openId = $state<string | null>(null);
  readonly open = $derived(
    this.openId === null ? null : (this.allEvents.find((e) => e.id === this.openId) ?? this.held.find((e) => e.id === this.openId) ?? null)
  );

  /** The side panels' steps the owner collapsed. */
  readonly steps = new PanelSteps();

  /** A part picked in the flow: the events it worked on, or all again when it is picked twice. */
  pickPart = (part: PartKey) => {
    if (part === 'scheduler') this.tab = 'wakeups';
    else this.tab = 'events';
    this.filters.part = this.filters.part === part || part === 'scheduler' ? null : part;
  };

  show = (e: HubEvent) => {
    this.openId = e.id;
  };

  /** The day before or after the one shown; never past today, when nothing has happened yet. */
  moveDay = (by: number) => {
    const next = shiftDay(this.day, by);
    if (next <= this.today) this.day = next;
  };

  toToday = () => {
    this.day = this.today;
  };
}
