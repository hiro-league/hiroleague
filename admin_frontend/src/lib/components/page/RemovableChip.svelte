<script lang="ts">
  /** One picked word in a list of them (a language, a name), with the button that takes it out. Built from shadcn-svelte's Badge. */
  import { X } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';

  interface Props {
    label: string;
    onremove: () => void;
  }
  let { label, onremove }: Props = $props();
</script>

<Badge variant="secondary" class="h-7 rounded-md pr-1 font-normal">
  {label}
  <button
    type="button"
    class="rounded p-0.5 text-muted-foreground hover:text-foreground"
    aria-label="Remove {label}"
    onclick={onremove}><X size={12} /></button
  >
</Badge>
