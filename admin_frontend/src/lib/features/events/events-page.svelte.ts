// mockup: the Events page. One day of what Hiro's parts did, from mock data (mock-events.ts): the tab in view, the
// events' filters, the part picked in the flow, and the event open in the side panel.
import { mockEvents } from './mock-events';
import { filterEvents, partCounts, type EventFilters, type HubEvent, type PartKey } from './events-model';

export type EventsTab = 'events' | 'held' | 'wakeups' | 'looks';

export class EventsPage {
  readonly now = Date.now();
  readonly data = mockEvents(this.now);
  readonly counts = partCounts(this.data.events, this.data.wakeups, this.data.rounds);
  readonly held = this.data.events.filter((e) => e.verdict === 'held');

  tab = $state<EventsTab>('events');
  filters = $state<EventFilters>({ kinds: [], verdicts: [], part: null, query: '' });
  readonly events = $derived(filterEvents(this.data.events, this.filters));

  /** The event open in the side panel. */
  openId = $state<string | null>(null);
  readonly open = $derived(this.data.events.find((e) => e.id === this.openId) ?? null);

  /** A part picked in the flow: the events it worked on, or all again when it is picked twice. */
  pickPart = (part: PartKey) => {
    if (part === 'scheduler') this.tab = 'wakeups';
    else this.tab = 'events';
    this.filters.part = this.filters.part === part || part === 'scheduler' ? null : part;
  };

  show = (e: HubEvent) => {
    this.openId = e.id;
  };
}
