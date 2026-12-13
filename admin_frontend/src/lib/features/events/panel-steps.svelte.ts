// The steps of the Events page's side panels (an event's journey, a wake, a run of memory extraction): which the
// owner collapsed, and the ids a step's block and body carry, so the strip at a panel's top can jump to one. A step
// stays collapsed from one row to the next, while the page is open.
export const blockId = (id: string) => `journey-block-${id}`;
export const bodyId = (id: string) => `journey-body-${id}`;

export class PanelSteps {
  collapsed = $state<Record<string, boolean>>({});
  toggle = (step: string) => {
    this.collapsed[step] = !this.collapsed[step];
  };
  open = (step: string) => {
    this.collapsed[step] = false;
  };
}
