<script lang="ts">
  // The round box that marks a time done. shadcn-svelte's Checkbox, larger, round and green.
  import { Checkbox } from '$kit/components/ui/checkbox/index.js';
  import type { ReminderTime } from './times';

  let { time, onmark }: { time: ReminderTime; onmark: () => void } = $props();
  const done = $derived(time.state === 'done');
</script>

<Checkbox
  bind:checked={() => done, () => onmark()}
  class="size-6 rounded-full border-2 transition-all hover:border-success active:scale-90 data-checked:border-success data-checked:bg-success dark:data-checked:border-success dark:data-checked:bg-success [&_svg]:size-3.5! [&_svg]:stroke-3"
  aria-label={done ? `"${time.reminder.title}" is done: take it back` : `Mark "${time.reminder.title}" done`}
  title={done ? 'Take it back' : 'Mark done'}
/>
