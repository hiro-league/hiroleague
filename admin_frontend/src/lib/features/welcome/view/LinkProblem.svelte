<script lang="ts">
  // A setup link that can't make an owner: opened without its code (typed by hand), used or replaced (how to get a new one, as the sign-in page says "Nobody
  // can sign in yet"), or opened on a core that has its owner already (the way to its sign-in).
  import { base } from '$app/paths';
  import { LogIn } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';

  let { problem }: { problem: 'none' | 'used' | 'owner' } = $props();
</script>

{#if problem !== 'owner'}
  <div class="grid gap-2 rounded-lg border border-warning/30 bg-warning/5 p-4 text-sm">
    <p class="font-semibold">
      {problem === 'none' ? 'Open the whole link the install printed: its code is part of it.' : 'This link was used already, or a newer one replaced it.'}
    </p>
    <p class="text-muted-foreground">{problem === 'none' ? 'Lost it? On the computer that runs Hiro, get a new one:' : 'On the computer that runs Hiro, get a new one:'}</p>
    <code class="rounded bg-muted px-2 py-1 font-mono text-xs">hiro setup link</code>
  </div>
{:else}
  <div class="grid gap-3 text-sm">
    <p class="text-center font-semibold">Hiro has its owner already.</p>
    <Button href="{base}/" data-sveltekit-reload><LogIn size={15} /> Sign in</Button>
  </div>
{/if}
