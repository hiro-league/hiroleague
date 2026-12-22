// The Events page: one of the house's days, or a span of them, of what Hiro's parts did, read from the core
// (lib/api/mind-events.ts): the days picked (today by default; a shortcut, or a first and last day on the calendar),
// the tab in view, the events' filters, the part picked in the flow, and the event open in the side panel. Each tab's
// list is a Resource, read again for other days and every half minute.
import { Resource } from '$kit/state/resource.svelte';
import { createTabPreferences } from '$lib/preferences/create-tab-preferences.svelte';
import { tabIds } from '$lib/shell/nav';
import { PanelSteps } from './panel-steps.svelte';
import { getMindEvents, getMindHeld, getMindLooks } from '$lib/api/mind-events';
import type { DaySpan } from '$lib/format/day-span';
import {
  dayKey,
  filterEvents,
  fromSpan,
  partCounts,
  shiftDays,
  shortcutDays,
  shortcutOf,
  toSpan,
  toHeldEvent,
  toHubEvent,
  toLookRound,
  type Days,
  type EventFilters,
  type HubEvent,
  type PartKey,
  type Shortcut
} from './events-model';

// wakes, runs: the initiation system's (Hiro Row 1 - Mind B), while its feature is on
export type EventsTab = 'events' | 'held' | 'looks' | 'wakes' | 'runs';

/** How often the lists are read again: nothing tells the page when a part works. */
const EVERY = 30_000;

export class EventsPage {
  readonly now = Date.now();
  readonly today = dayKey(new Date(this.now));
  /** The days shown: today alone by default. */
  days = $state<Days>({ first: this.today, last: this.today });
  /** More than one day: the lists are grouped by day. */
  readonly many = $derived(this.days.first !== this.days.last);
  readonly span = $derived(toSpan(this.days));
  readonly shortcut = $derived(shortcutOf(this.days, this.today));
  readonly canLater = $derived(shiftDays(this.days, 1, this.today) !== null);

  readonly eventsData = new Resource((signal) => getMindEvents(this.days, signal), { every: EVERY });
  // What the gate holds is now's, on any days
  readonly heldData = new Resource((signal) => getMindHeld(signal), { every: EVERY });
  readonly looksData = new Resource((signal) => getMindLooks(this.days, signal), { every: EVERY });

  readonly allEvents = $derived((this.eventsData.data?.events ?? []).map(toHubEvent));
  readonly held = $derived((this.heldData.data?.held ?? []).map(toHeldEvent));
  readonly rounds = $derived((this.looksData.data?.rounds ?? []).map(toLookRound));
  readonly counts = $derived(partCounts(this.allEvents, this.rounds));

  /** The tab is the address's (`?tab=`: the side menu's icons link to it); a visit that names none starts on Events. */
  readonly #tabs = createTabPreferences<EventsTab>({ defaultTab: 'events', allowed: tabIds('/events') });
  filters = $state<EventFilters>({ kinds: [], verdicts: [], part: null, query: '' });
  readonly events = $derived(filterEvents(this.allEvents, this.filters));

  /** The event open in the side panel: one of the day's, or one the gate holds. */
  openId = $state<string | null>(null);
  readonly open = $derived(
    this.openId === null ? null : (this.allEvents.find((e) => e.id === this.openId) ?? this.held.find((e) => e.id === this.openId) ?? null)
  );

  /** The side panels' steps the owner collapsed. */
  readonly steps = new PanelSteps();

  constructor() {
    this.#tabs.initialize();
  }

  get tab(): EventsTab {
    return this.#tabs.activeTab;
  }

  set tab(tab: EventsTab) {
    if (tab !== this.tab) void this.#tabs.setActiveTab(tab);
  }

  /** For the page's `onAddress`. */
  followAddress = () => this.#tabs.followAddress();

  /** A part picked in the flow: the events it worked on, or all again when it is picked twice. (The scheduler is a
   * link to Background work, never picked.) */
  pickPart = (part: PartKey) => {
    this.tab = 'events';
    this.filters.part = this.filters.part === part ? null : part;
  };

  show = (e: HubEvent) => {
    this.openId = e.id;
  };

  /** The same number of days before or after; never starting past today, when nothing has happened yet. */
  shift = (dir: -1 | 1) => {
    const next = shiftDays(this.days, dir, this.today);
    if (next) this.days = next;
  };

  /** Days picked on the calendar, kept to what the core reads. */
  setSpan = (s: DaySpan) => {
    this.days = fromSpan(s, this.today);
  };

  pick = (s: Shortcut) => {
    this.days = shortcutDays(s, this.today);
  };
}
