<script lang="ts">
  import { onAddress } from '$lib/preferences/create-tab-preferences.svelte';
  import { onMount } from 'svelte';
  import { who } from '$kit/state/who.svelte';
  import { shownTabWords } from '$lib/shell/page-tabs';
  import PageHeader from '$kit/ui/page-header.svelte';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import PageTabs from '$kit/ui/page-tabs.svelte';
  import { createServerPreferences } from '$lib/preferences/server-preferences.svelte';
  import type { ServerTabPreference } from '$lib/preferences/keys';
  import { isFeatureActive } from '$lib/shell/features';
  import { toast } from '$kit/ui/toast.svelte';
  import MetricsTab from '$lib/features/metrics/MetricsTab.svelte';
  import GatewaysTab from './view/GatewaysTab.svelte';
  import WorkspacesTab from './view/WorkspacesTab.svelte';
  import SetupTab from './view/SetupTab.svelte';

  const prefs = createServerPreferences();

  // The page's tabs, as the side menu has them (lib/shell/nav.ts): Gateways and Metrics only while their feature is
  // active, there and in the tabs an address may name (server-preferences).
  const tabsShown = $derived(shownTabWords<ServerTabPreference>(who.me, '/server'));

  onMount(() => {
    prefs.initialize();
  });

  onAddress(prefs.followAddress);
</script>

<section class={ADMIN_PAGE_MAX_W}>
  <PageHeader title="Server">
    {#snippet tabs()}
    <PageTabs
      label="Server sections"
      tabs={tabsShown}
      value={prefs.activeTab}
      onchange={(id) => prefs.setActiveTab(id)}
    />
    {/snippet}
  </PageHeader>
  

  {#if prefs.activeTab === 'setup'}
    <SetupTab />
  {:else if prefs.activeTab === 'gateways' && isFeatureActive('gateway')}
    <GatewaysTab notify={toast.show} />
  {:else if prefs.activeTab === 'metrics' && isFeatureActive('metrics')}
    <MetricsTab notify={toast.show} />
  {:else}
    <WorkspacesTab notify={toast.show} />
  {/if}
</section>

