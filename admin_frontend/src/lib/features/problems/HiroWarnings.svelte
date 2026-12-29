<script lang="ts">
  // What is wrong with Hiro now, on a chat page: a warning of the page, never a message of Hiro's (the notices
  // themselves go to WhatsApp). An AI limit that is close, a part of the core that is down: what, since when, what helps,
  // and a link to where it is fixed. It goes by itself when the problem ends. What stops Hiro for everyone is in the bar
  // above every page (CriticalBar), and the apps and the house are on the dashboard's card.
  import { base } from '$app/paths';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Resource } from '$kit/state/resource.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import { listOfHiro } from '$lib/api/problems';
  import { hrefOf, warningLine } from './problem-rows';

  type Props = { dense?: boolean };
  let { dense = false }: Props = $props();

  // A round that fails (the core restarting) keeps the last answer; the server-starting banner says the rest.
  const problems = new Resource(listOfHiro, { every: 30_000 });
</script>

{#each problems.data ?? [] as problem (problem.id)}
  <Notice
    tone={problem.tone === 'error' ? 'error' : 'warning'}
    title={problem.title}
    message={warningLine(problem)}
    size={dense ? 'sm' : 'default'}
    class="shrink-0"
  >
    {#snippet actions()}
      <Button size="sm" variant="outline" href={hrefOf(problem, [], base)}>Open</Button>
    {/snippet}
  </Notice>
{/each}
