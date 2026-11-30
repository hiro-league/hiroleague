<script lang="ts">
  // The dashboard's Getting started list (the owner's): every setup item of the core as a task, the done ones first
  // with a check mark, the rest each a link to the page that sets it, and how far along the whole list is. The welcome
  // wizard ends here: it does the needed ones, and this list holds what is left. Read from the core's setup list
  // (`setup_list`, the same as `hiro setup`). The bar is plain markup: shadcn-svelte's Progress isn't in the UI kit.
  import { base } from '$app/paths';
  import { ChevronRight, Circle, CircleCheck } from '@lucide/svelte';
  import * as Item from '$kit/components/ui/item/index.js';
  import { Resource } from '$kit/state/resource.svelte';
  import Panel from '$kit/ui/panel.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import { getSetup } from '$lib/api/setup';

  const tasks = new Resource((signal) => getSetup(signal).then((list) => list.sources.find((s) => s.name === 'hiroleague')?.items ?? []));
  // Done first, each group in the items' own order.
  const ordered = $derived([...(tasks.data ?? [])].sort((a, b) => Number(b.done) - Number(a.done)));
  const done = $derived(ordered.filter((t) => t.done).length);
  const percent = $derived(ordered.length ? Math.round((done / ordered.length) * 100) : 0);
</script>

<Panel title="Getting started" contentClass="grid gap-3">
  <ResourceView resource={tasks} loadingLabel="Loading…" errorTitle="Could not load the list" quiet>
    {#snippet children()}
      <div class="flex items-center gap-3">
        <div class="h-2 flex-1 overflow-hidden rounded-full bg-muted" role="progressbar" aria-label="Getting started" aria-valuemin={0} aria-valuemax={ordered.length} aria-valuenow={done}>
          <div class="h-full rounded-full bg-success transition-[width]" style:width="{percent}%"></div>
        </div>
        <span class="shrink-0 font-sans text-sm text-muted-foreground"><span class="font-medium text-foreground">{done} of {ordered.length}</span> done</span>
      </div>
      <Item.Group class="grid gap-1">
        {#each ordered as task (task.id)}
          {#if task.done}
            <Item.Root size="xs" class="text-muted-foreground">
              <Item.Media><CircleCheck class="size-4 text-success" aria-label="Done" /></Item.Media>
              <Item.Content><Item.Title class="font-normal">{task.title}</Item.Title></Item.Content>
            </Item.Root>
          {:else}
            <Item.Root size="xs" variant="outline">
              {#snippet child({ props })}
                <a href="{base}{task.link.path}" {...props}>
                  <Item.Media><Circle class="size-4 text-muted-foreground" aria-label="To do" /></Item.Media>
                  <Item.Content><Item.Title>{task.title}</Item.Title></Item.Content>
                  <Item.Actions><ChevronRight class="size-4 text-muted-foreground" /></Item.Actions>
                </a>
              {/snippet}
            </Item.Root>
          {/if}
        {/each}
      </Item.Group>
    {/snippet}
  </ResourceView>
</Panel>
