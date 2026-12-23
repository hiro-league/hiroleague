<script lang="ts">
  // The bar above every page while something critical is down (runtime/problems.py says what is): what, since when, what
  // helps, and a link to where it is fixed. One line per problem. It can't be dismissed: it goes by itself when the
  // problem ends. Shown to those who may open Extensions.
  // The kit's Notice is a box inside a page; this is a line of the shell, shaped like the "Viewing as" bar.
  import { base } from '$app/paths';
  import { TriangleAlert } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { dateTime } from '$kit/format/time';
  import { Resource } from '$kit/state/resource.svelte';
  import { cn } from '$kit/utils';
  import { listCritical } from '$lib/api/problems';
  import { ADMIN_SHELL_HEADER_PADDING } from '$lib/styling/admin-tokens';

  // A round that fails (the core restarting) keeps the last answer; the server-starting banner says the rest.
  const problems = new Resource(listCritical, { every: 30_000 });
</script>

{#each problems.data ?? [] as problem (problem.id)}
  <div role="alert" class={cn('flex items-center gap-3 border-b border-destructive/40 bg-destructive/15 py-2 font-sans text-sm', ADMIN_SHELL_HEADER_PADDING)}>
    <TriangleAlert class="size-4 shrink-0 text-destructive" aria-hidden="true" />
    <p class="min-w-0 flex-1">
      <span class="font-semibold">{problem.title}</span>{problem.since ? ` since ${dateTime(problem.since)}` : ''}. {problem.fix}
    </p>
    <Button size="sm" variant="outline" class="shrink-0" href="{base}{problem.path}">Open</Button>
  </div>
{/each}
