<script lang="ts">
  // The keys the server's environment holds for providers not connected yet: listed by provider and variable name, the
  // ones ticked are added. One its provider refuses stays, with why.
  // Built from: shadcn-svelte's Dialog, Item, Checkbox and Button, the kit's Loading, EmptyState and Feedback.
  import { Button } from '$kit/components/ui/button/index.js';
  import { Checkbox } from '$kit/components/ui/checkbox/index.js';
  import * as Dialog from '$kit/components/ui/dialog/index.js';
  import * as Item from '$kit/components/ui/item/index.js';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import Feedback from '$kit/ui/feedback.svelte';
  import Loading from '$kit/ui/loading.svelte';
  import type { ProvidersPage } from './providers-page.svelte';

  let { p }: { p: ProvidersPage } = $props();
  const busy = $derived(p.envWork.busy);
  const count = $derived(p.envPicked.length);
</script>

<Dialog.Root open={p.envOpen} onOpenChange={(next) => { if (!next) p.closeEnv(); }}>
  <Dialog.Content class="max-h-[calc(100vh-2rem)] overflow-y-auto sm:max-w-lg">
    <Dialog.Header><Dialog.Title>Keys in the environment</Dialog.Title></Dialog.Header>
    {#if p.envKeys === null}
      {#if busy}<Loading label="Looking…" />{/if}
    {:else if p.envKeys.length === 0}
      <EmptyState message="No keys for providers not connected yet" />
    {:else}
      <Item.Group class="gap-1">
        {#each p.envKeys as key (key.provider_id)}
          {@const answer = p.envAnswers[key.provider_id]}
          <Item.Root variant="outline" size="sm">
            <Item.Media>
              <Checkbox
                checked={p.envPicked.includes(key.provider_id)}
                disabled={busy}
                aria-label="Add {key.display_name}"
                onCheckedChange={(on) => p.pickEnv(key.provider_id, on === true)}
              />
            </Item.Media>
            <Item.Content>
              <Item.Title>{key.display_name}</Item.Title>
              <Item.Description class="font-mono text-xs">{key.env}</Item.Description>
              {#if answer?.words}
                <p class={answer.key === 'refused' ? 'text-xs text-destructive' : 'text-xs text-warning'} role="alert">{answer.words}</p>
              {/if}
            </Item.Content>
          </Item.Root>
        {/each}
      </Item.Group>
    {/if}
    <Feedback action={p.envWork} />
    <Dialog.Footer class="flex-wrap gap-2">
      <Button variant="outline" disabled={busy} onclick={p.closeEnv}>{p.envKeys?.length ? 'Cancel' : 'Close'}</Button>
      {#if p.envUnclear.length}
        <Button variant="outline" disabled={busy} onclick={() => void p.addEnv(p.envUnclear, false)}>Add without checking</Button>
      {/if}
      {#if p.envKeys?.length}
        <Button disabled={busy || !count} onclick={() => void p.addEnv(p.envPicked)}>{busy ? 'Checking…' : count ? `Add ${count}` : 'Add'}</Button>
      {/if}
    </Dialog.Footer>
  </Dialog.Content>
</Dialog.Root>
