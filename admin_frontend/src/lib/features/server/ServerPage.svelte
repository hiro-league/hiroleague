<script lang="ts">
  import { onAddress } from '$lib/preferences/create-tab-preferences.svelte';
  import { onMount, untrack } from 'svelte';
  import { who } from '$kit/state/who.svelte';
  import { shownTabWords } from '$lib/shell/page-tabs';
  import PageHeader from '$kit/ui/page-header.svelte';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import PageTabs from '$kit/ui/page-tabs.svelte';
  import { createServerPreferences } from '$lib/preferences/server-preferences.svelte';
  import type { ServerTabPreference } from '$lib/preferences/keys';
  import { isFeatureActive } from '$lib/shell/features';
  import { toast } from '$kit/ui/toast.svelte';
  import ExtensionsTab from '$lib/features/extensions/ExtensionsTab.svelte';
  import MetricsTab from '$lib/features/metrics/MetricsTab.svelte';
  import GatewaysTab from './view/GatewaysTab.svelte';
  import WorkspacesTab from './view/WorkspacesTab.svelte';

  const prefs = createServerPreferences();

  // The page's tabs, as the side menu has them (lib/shell/nav.ts): each for its own right (the server's, the
  // extensions'), Gateways and Metrics only while their feature is active, there and in the tabs an address may name
  // (server-preferences). One this person may not open falls back to the first they may.
  const tabsShown = $derived(shownTabWords<ServerTabPreference>(who.me, '/server'));
  const active = $derived(tabsShown.some((t) => t.id === prefs.activeTab) ? prefs.activeTab : tabsShown[0].id);
  $effect(() => {
    if (active !== prefs.activeTab) untrack(() => void prefs.setActiveTab(active));
  });

  onMount(() => {
    prefs.initialize();
  });

  onAddress(prefs.followAddress);
</script>

<!-- grid-cols-1: a wide table scrolls inside its card instead of widening the page -->
<section class={[ADMIN_PAGE_MAX_W, 'grid-cols-1']}>
  <PageHeader title="Server & Extensions">
    {#snippet tabs()}
    <PageTabs
      label="Server and extensions"
      tabs={tabsShown}
      value={active}
      onchange={(id) => prefs.setActiveTab(id)}
    />
    {/snippet}
  </PageHeader>

  {#if active === 'extensions'}
    <ExtensionsTab />
  {:else if active === 'gateways' && isFeatureActive('gateway')}
    <GatewaysTab notify={toast.show} />
  {:else if active === 'metrics' && isFeatureActive('metrics')}
    <MetricsTab notify={toast.show} />
  {:else}
    <WorkspacesTab notify={toast.show} />
  {/if}
</section>

