<script lang="ts">
  import { afterNavigate } from '$app/navigation';
  import { onMount } from 'svelte';
  import { Brain, Clock, Share2, Sparkles, UserRound } from '@lucide/svelte';
  import PageHeader from '$kit/ui/page-header.svelte';
  import PageTabs from '$kit/ui/page-tabs.svelte';
  import type { PageTab } from '$kit/ui/page-tabs.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import GraphPanel from '$kit/memory/graph/graph-panel.svelte';
  import { createGraphModel } from '$kit/memory/graph/state/create-graph-model.svelte';
  import MemoriesPanel from '$kit/memory/memories/memories-panel.svelte';
  import { MEMORIES_A11Y } from '$kit/memory/memories/shared/memories-a11y';
  import { ADMIN_PAGE_MAX_W_WIDE } from '$lib/styling/admin-tokens';
  import { createMemoriesPreferences } from '$lib/preferences/memories-preferences.svelte';
  import type { MemoriesTabPreference } from '$lib/preferences/keys';
  import { chatOverlay } from '$lib/features/chat-channels/overlay/chat-overlay-store.svelte';
  import { adminMemorySource } from './state/memory-source';
  // What Hiro knows about a person (Hiro Row 1 - Mind B): About you and short-term memory, from the core
  import FilterBar from '$kit/ui/filter-bar.svelte';
  import OptionChips from '$kit/ui/option-chips.svelte';
  import { HiroKnowsTabs } from '$lib/features/hiro-knows/hiro-knows-tabs.svelte';
  import AboutYouTab from '$lib/features/hiro-knows/AboutYouTab.svelte';
  import ShortTermTab from '$lib/features/hiro-knows/ShortTermTab.svelte';
  // mockup: the Skills tab, on mock data
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import { SkillsMock } from '$lib/features/hiro-knows/skills-mock.svelte';
  import SkillsTab from '$lib/features/hiro-knows/SkillsTab.svelte';

  const knows = new HiroKnowsTabs();
  const skills = new SkillsMock();
  const PERSON_TABS: readonly MemoriesTabPreference[] = ['about', 'short-term'];

  // The memories table and the entity graph are the UI kit's pieces (kit memory/), fed by the admin's
  // data source: its own API calls for the selected workspace, and the knowledge events stream for live
  // graph updates.
  const tabPrefs = createMemoriesPreferences();

  // The graph's live updates run at the page level so deltas keep accumulating even while the Memories
  // tab shows; the panel still owns rendering and its first load.
  let graphError = $state<string | null>(null);
  const graph = createGraphModel({ source: adminMemorySource, setError: (msg) => (graphError = msg) });

  onMount(() => {
    tabPrefs.initialize();
    return graph.connectEvents();
  });

  afterNavigate(() => {
    tabPrefs.syncActiveTabFromUrl();
  });

  const tabDescriptors: readonly PageTab<MemoriesTabPreference>[] = [
    {
      id: 'memories',
      label: 'Memories',
      kind: 'pane',
      icon: Brain,
      htmlId: MEMORIES_A11Y.memoriesTab,
      ariaControls: MEMORIES_A11Y.memoriesPanel
    },
    { id: 'graph', label: 'Graph', kind: 'pane', icon: Share2 },
    { id: 'about', label: 'About you', kind: 'pane', icon: UserRound },
    { id: 'short-term', label: 'Short-term', kind: 'pane', icon: Clock },
    // mockup
    { id: 'skills', label: 'Skills', kind: 'pane', icon: Sparkles }
  ];
</script>

<svelte:head>
  <title>Memories - Hiro Admin</title>
</svelte:head>

<section class={ADMIN_PAGE_MAX_W_WIDE}>
  <PageHeader title="Memories" description="Long-term agent memory (Graphiti facts) for the selected workspace.">
    {#snippet tabs()}
    <PageTabs
      label="Memories sections"
      tabs={tabDescriptors}
      value={tabPrefs.activeTab}
      onchange={(id) => {
        void tabPrefs.setActiveTab(id);
      }}
    />
    {/snippet}
    {#if PERSON_TABS.includes(tabPrefs.activeTab)}
      <FilterBar class="items-center">
        <OptionChips
          label="Person"
          value={knows.person}
          options={(knows.people.data?.people ?? []).map((p) => ({ id: p.person_id, label: p.name }))}
          onchange={(v) => (knows.picked = v)}
        />
        <!-- A person's memories are kept per character: a choice only when the house has more than one -->
        {#if (knows.characters.data?.length ?? 0) > 1}
          <OptionChips
            label="Character"
            value={knows.character}
            options={(knows.characters.data ?? []).map((c) => ({ id: c.id, label: c.name }))}
            onchange={(v) => (knows.pickedCharacter = v)}
          />
        {/if}
      </FilterBar>
    {:else if tabPrefs.activeTab === 'skills'}
      <!-- mockup -->
      <FilterBar class="items-center">
        <OptionChips label="Person" value={skills.person} options={skills.people.map((p) => ({ id: p.id, label: p.name }))} onchange={(v) => (skills.person = v)} />
        <MockupBadge />
      </FilterBar>
    {/if}
  </PageHeader>

  {#if tabPrefs.activeTab === 'graph' && graphError}
    <Notice message={graphError} />
  {/if}

  <!-- The table stays mounted while the Graph tab shows, so going back keeps its rows (it owns its controller). -->
  <MemoriesPanel source={adminMemorySource} hidden={tabPrefs.activeTab !== 'memories'} />
  {#if tabPrefs.activeTab === 'graph'}
    <GraphPanel
      {graph}
      overlayOpen={chatOverlay.open}
      emptyMessage="No graph yet — build it from the Add tab (enable “build entity graph”)."
    />
  {:else if tabPrefs.activeTab === 'about'}
    <AboutYouTab c={knows} />
  {:else if tabPrefs.activeTab === 'short-term'}
    <ShortTermTab c={knows} />
  {:else if tabPrefs.activeTab === 'skills'}
    <SkillsTab c={skills} />
  {/if}
</section>
