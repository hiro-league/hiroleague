<script lang="ts" module>
  import type { PartKey } from './events-model';
  import type { FlowPart } from './initiation/one-flow-mock';

  /** A box of the flow: one of Hiro's parts, one of the initiation system's, or the people's own messages. */
  export type FlowBox = PartKey | FlowPart | 'messages';
  /** One row's path through the flow: for each box it went through, the blocks of its panel the box jumps to, each
   *  with the number its block shows. */
  export type FlowPath = Partial<Record<FlowBox, { id: string; n: number; label: string }[]>>;
</script>

<script lang="ts">
  // The flow of Hiro's parts as a diagram, for a side panel: every part a box, an arrow for each way an event can go,
  // and one row's path drawn over it (its boxes and arrows lit). A lit box carries the numbers of the panel's blocks
  // it stands for, the same numbers the blocks show: a click on one jumps there.
  //
  // New: the diagram (closest: this folder's PartsFlow, the page's flow, which has one arrow between its columns and
  // counts in its boxes; the design's Diagram 1).
  import { cn } from '$lib/utils';
  import { PART_NAME } from './events-model';
  // mockup: the initiation system's parts (Hiro Row 1 - Mind B, phase 1)
  import { FLOW_PART_NAME } from './initiation/one-flow-mock';

  interface Props {
    path: FlowPath;
    onjump: (id: string) => void;
    /** Whether the people's messages and the initiation system's parts are drawn. */
    extras?: boolean;
  }
  let { path, onjump, extras = false }: Props = $props();

  const NAME: Record<FlowBox, string> = { ...PART_NAME, ...FLOW_PART_NAME, messages: 'Your messages' };

  /** Every way an event can go from one part to the next. */
  const EDGES: [FlowBox, FlowBox][] = [
    ['messages', 'hub'],
    ['reminders', 'hub'],
    ['scheduler', 'hub'],
    ['scheduler', 'trigger'],
    ['trigger', 'initiation'],
    ['initiation', 'hub'],
    ['hub', 'gate'],
    ['gate', 'turn'],
    ['gate', 'delivery'],
    ['turn', 'extraction']
  ];

  const BOX_H = 30;
  const ROW = 40;
  const GAP = 22;
  /** Room over the first row for the numbers, which sit on a box's top edge. */
  const TOP = 12;

  interface Placed {
    key: FlowBox;
    x: number;
    y: number;
    w: number;
  }
  /** Where each box sits: the senders in the first column (the initiation turn beside its trigger), then the hub,
   *  the gate, and where an event ends. */
  const placed = $derived.by(() => {
    const widths = [124, extras ? 108 : 0, 88, 120, 128, extras ? 132 : 0];
    const xs: number[] = [];
    let x = 0;
    for (const w of widths) {
      xs.push(x);
      if (w) x += w + GAP;
    }
    const at = (key: FlowBox, col: number, row: number): Placed => ({ key, x: xs[col], y: TOP + row * ROW, w: widths[col] });
    const boxes = extras
      ? [
          at('messages', 0, 0),
          at('reminders', 0, 1),
          at('scheduler', 0, 2),
          at('trigger', 0, 3),
          at('initiation', 1, 3),
          at('hub', 2, 1.5),
          at('gate', 3, 1.5),
          at('turn', 4, 0.75),
          at('delivery', 4, 2.25),
          at('extraction', 5, 0.75)
        ]
      : [at('reminders', 0, 0), at('scheduler', 0, 1), at('hub', 2, 0.5), at('gate', 3, 0.5), at('turn', 4, 0), at('delivery', 4, 1)];
    const rows = extras ? 4 : 2;
    return { boxes, width: x - GAP, height: TOP + (rows - 1) * ROW + BOX_H + 2 };
  });

  /** An arrow is on the path when both its boxes are; a sender that woke another part first reached the hub through
   *  it, not by its own arrow. */
  function lit(a: FlowBox, b: FlowBox): boolean {
    if (!path[a] || !path[b]) return false;
    return !(b === 'hub' && EDGES.some(([from, to]) => from === a && to !== 'hub' && path[to]));
  }

  /** Each arrow drawn: its line and its head. Side by side it leaves a box's right and curves to the next one's left;
   *  one over the other it goes straight down. */
  const arrows = $derived.by(() => {
    const by = new Map(placed.boxes.map((b) => [b.key, b]));
    const out: { key: string; line: string; head: string; on: boolean }[] = [];
    for (const [a, b] of EDGES) {
      const from = by.get(a);
      const to = by.get(b);
      if (!from || !to) continue;
      const key = `${a}-${b}`;
      if (from.x === to.x) {
        const x = from.x + from.w / 2;
        const y = to.y;
        out.push({ key, line: `M ${x} ${from.y + BOX_H} L ${x} ${y - 4}`, head: `${x},${y} ${x - 3.5},${y - 6} ${x + 3.5},${y - 6}`, on: lit(a, b) });
      } else {
        const x1 = from.x + from.w;
        const y1 = from.y + BOX_H / 2;
        const x2 = to.x;
        const y2 = to.y + BOX_H / 2;
        const mid = (x1 + x2) / 2;
        out.push({
          key,
          line: `M ${x1} ${y1} C ${mid} ${y1}, ${mid} ${y2}, ${x2 - 5} ${y2}`,
          head: `${x2},${y2} ${x2 - 6},${y2 - 3.5} ${x2 - 6},${y2 + 3.5}`,
          on: lit(a, b)
        });
      }
    }
    // the path's arrows last, so they are drawn over the others
    return out.sort((p, q) => Number(p.on) - Number(q.on));
  });
</script>

<div class="overflow-x-auto">
  <div class="relative" style:width="{placed.width}px" style:height="{placed.height}px">
    <svg class="absolute inset-0" width={placed.width} height={placed.height} aria-hidden="true">
      {#each arrows as a (a.key)}
        <path d={a.line} fill="none" class={a.on ? 'stroke-primary' : 'stroke-muted-foreground/60'} stroke-width={a.on ? 2 : 1.25} />
        <polygon points={a.head} class={a.on ? 'fill-primary' : 'fill-muted-foreground/60'} />
      {/each}
    </svg>
    {#each placed.boxes as b (b.key)}
      {@const jumps = path[b.key]}
      <div
        class={cn(
          'absolute flex items-center rounded-md border bg-card px-2 text-xs',
          jumps ? 'border-primary bg-primary/15 font-medium ring-1 ring-primary/40' : 'text-muted-foreground'
        )}
        style:left="{b.x}px"
        style:top="{b.y}px"
        style:width="{b.w}px"
        style:height="{BOX_H}px"
      >
        <span class="truncate">{NAME[b.key]}</span>
        {#if jumps}
          <span class="absolute -top-2.5 right-1 flex gap-0.5">
            {#each jumps as j (j.id)}
              <button
                type="button"
                class="grid size-[18px] place-items-center rounded-full bg-primary text-[10px] font-semibold text-primary-foreground tabular-nums outline-offset-2 hover:ring-2 hover:ring-primary/50"
                title={j.label}
                aria-label="Go to {j.n}, {j.label}"
                onclick={() => onjump(j.id)}>{j.n}</button
              >
            {/each}
          </span>
        {/if}
      </div>
    {/each}
  </div>
</div>
