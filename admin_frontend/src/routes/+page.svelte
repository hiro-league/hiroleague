<script lang="ts">
  import { onMount } from 'svelte';
  import { RefreshCw } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import PageHeader from '$kit/ui/page-header.svelte';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import DashboardPanel from '$lib/features/dashboard/DashboardPanel.svelte';
  import GettingStartedCard from '$lib/features/dashboard/GettingStartedCard.svelte';
  import NeedsAttentionCard from '$lib/features/problems/NeedsAttentionCard.svelte';
  import { can } from '$kit/state/pages';
  import { who } from '$kit/state/who.svelte';
  import { adminSession } from '$lib/runtime/admin-session.svelte';
  import { createDashboardController } from '$lib/features/dashboard/state/dashboard-controller.svelte';
  import AppsCard from '$lib/features/apps/AppsCard.svelte';
  import WhatsNewDialog from '$lib/features/dashboard/WhatsNewDialog.svelte';

  const ctrl = createDashboardController();

  onMount(() => {
    void ctrl.load();
  });
</script>

<svelte:head>
  <title>Dashboard - Hiro Core</title>
</svelte:head>

<section class={ADMIN_PAGE_MAX_W}>
  <PageHeader title="Dashboard">
    {#snippet actions()}
      <Button variant="outline" size="sm" disabled={ctrl.loading} onclick={() => void ctrl.load()}>
        <RefreshCw size={14} /> Refresh
      </Button>
    {/snippet}
  </PageHeader>

  <!-- Laid out by the room the page has (not the window: the menu may be open or not). Wide: the apps with the tiles
       under them, then what needs attention (for those who may open Extensions), then the owner's Getting started at
       the far right. Narrower: the apps, the two cards side by side while they fit, then the tiles. A card someone
       doesn't have, or with nothing to show, takes no room. -->
  <div class="@container">
    <div class="flex flex-wrap items-start gap-4">
      <div class="contents @4xl:grid @4xl:min-w-0 @4xl:flex-1 @4xl:gap-4">
        <div class="order-1 w-full min-w-0 empty:hidden"><AppsCard /></div>
        <div class="order-4 w-full min-w-0"><DashboardPanel {ctrl} /></div>
      </div>
      {#if can(who.me, 'extensions')}
        <div class="order-2 w-full min-w-0 empty:hidden @xl:w-auto @xl:flex-[3_1_0%] @4xl:w-72 @4xl:flex-none"><NeedsAttentionCard /></div>
      {/if}
      {#if adminSession.owner}
        <div class="order-3 w-full min-w-0 @xl:w-auto @xl:flex-[2_1_0%] @4xl:w-56 @4xl:flex-none"><GettingStartedCard /></div>
      {/if}
    </div>
  </div>
</section>

<!-- Onboarding, phase 6: a core upgrade's What's new, once -->
<WhatsNewDialog />
