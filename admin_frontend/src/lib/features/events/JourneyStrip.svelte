<script lang="ts">
  // The strip at the top of a side panel on the Events page: the flow of Hiro's parts as a diagram, with the path of
  // the row open lit. A lit part carries the numbers of the panel's blocks it stands for: a click jumps to one, and
  // opens it when it is collapsed. It stays in view while the panel scrolls.
  //
  // Built from: this folder's PathFlow.
  import PathFlow, { type FlowPath } from './PathFlow.svelte';
  import { blockId } from './panel-steps.svelte';

  interface Props {
    path: FlowPath;
    /** Whether the people's messages and the initiation system's parts are drawn (mockup: while its switch is on). */
    extras: boolean;
    /** Before the jump: open the block when it is collapsed. */
    onjump: (id: string) => void;
  }
  let { path, extras, onjump }: Props = $props();

  function jump(id: string) {
    onjump(id);
    document.getElementById(blockId(id))?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
</script>

<nav class="sticky top-0 z-10 -mx-4 border-b bg-popover px-4 pt-1 pb-2" aria-label="The path through Hiro's parts">
  <PathFlow {path} {extras} onjump={jump} />
</nav>
