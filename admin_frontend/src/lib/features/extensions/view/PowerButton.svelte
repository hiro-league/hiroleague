<script lang="ts">
  // The switch of an extension the core starts and stops: a power button, green while it is on. It turns while the
  // extension starts or stops, which takes seconds.
  import { Power } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Spinner } from '$kit/components/ui/spinner/index.js';

  interface Props {
    label: string;
    on: boolean;
    busy: boolean;
    disabled: boolean;
    onpress: () => void;
  }
  let { label, on, busy, disabled, onpress }: Props = $props();
</script>

<Button
  size="icon"
  variant="outline"
  role="switch"
  aria-checked={on}
  aria-label={label}
  title={on ? `${label} is on: turn it off` : `${label} is off: turn it on`}
  disabled={disabled || busy}
  onclick={onpress}
  class={['rounded-full', on ? 'border-success/60 bg-success/15 text-success hover:bg-success/25 hover:text-success' : 'text-muted-foreground']}
>
  {#if busy}
    <Spinner />
  {:else}
    <Power size={16} strokeWidth={2.5} />
  {/if}
</Button>
