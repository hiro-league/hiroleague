<script lang="ts">
  // The dashboard's card of problems that can wait: the core's own and those the house's health app (NetHiro) sees, each
  // a link to where it is dealt with. Not shown when there are none. Built from the kit's Panel, Item and StatusDot, the
  // way Getting started is.
  import { base } from '$app/paths';
  import { ChevronRight, ExternalLink } from '@lucide/svelte';
  import { listApps } from '$kit/api/apps';
  import { Button } from '$kit/components/ui/button/index.js';
  import * as Item from '$kit/components/ui/item/index.js';
  import { Resource } from '$kit/state/resource.svelte';
  import Panel from '$kit/ui/panel.svelte';
  import StatusDot from '$kit/ui/status-dot.svelte';
  import { listAttention } from '$lib/api/problems';
  import { hrefOf, problemLine, shownFirst } from './problem-rows';

  const problems = new Resource(listAttention, { every: 60_000 });
  const apps = new Resource(listApps);
  let all = $state(false);
  const rows = $derived(problems.data ?? []);
  const shown = $derived(all ? rows : shownFirst(rows));
</script>

{#if rows.length}
  <Panel title="Needs attention">
    <Item.Group class="grid grid-cols-1 gap-1">
      {#each shown as problem (problem.id)}
        {@const line = problemLine(problem)}
        <Item.Root size="xs" variant="outline">
          {#snippet child({ props })}
            <a href={hrefOf(problem, apps.data ?? [], base)} target={problem.app ? '_blank' : undefined} rel="noopener" {...props}>
              <Item.Media class="mt-1"><StatusDot tone={problem.tone} label={problem.tone === 'error' ? 'Down' : 'Warning'} /></Item.Media>
              <Item.Content class="min-w-0">
                <Item.Title>{problem.title}</Item.Title>
                <Item.Description class="truncate text-xs" title={line}>{line}</Item.Description>
              </Item.Content>
              <Item.Actions>
                {#if problem.app}<ExternalLink class="size-4 text-muted-foreground" />{:else}<ChevronRight class="size-4 text-muted-foreground" />{/if}
              </Item.Actions>
            </a>
          {/snippet}
        </Item.Root>
      {/each}
    </Item.Group>
    {#if rows.length > shown.length}
      <Button size="sm" variant="ghost" class="mt-1" onclick={() => (all = true)}>{rows.length - shown.length} more</Button>
    {/if}
  </Panel>
{/if}
