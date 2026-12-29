<script lang="ts">
  import { onAddress } from '$lib/preferences/create-tab-preferences.svelte';
  import { onMount } from 'svelte';
  import { who } from '$kit/state/who.svelte';
  import { isFeatureActive } from '$lib/shell/features';
  import { shownTabs } from '$lib/shell/page-tabs';
  import PageHeader from '$kit/ui/page-header.svelte';
  import PageTabs from '$kit/ui/page-tabs.svelte';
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
  // What Hiro knows about a person (Hiro Row 1 - Mind B): the facts skill by skill, short-term memory and the skills as they stand
  // for them, from the core
  import FilterBar from '$kit/ui/filter-bar.svelte';
  import OptionChips from '$kit/ui/option-chips.svelte';
  import { HiroKnowsTabs } from '$lib/features/hiro-knows/hiro-knows-tabs.svelte';
  import UserDataTab from '$lib/features/hiro-knows/UserDataTab.svelte';
  import ShortTermTab from '$lib/features/hiro-knows/ShortTermTab.svelte';
  import { PersonSkills } from '$lib/features/hiro-knows/person-skills.svelte';
  import SkillsTab from '$lib/features/hiro-knows/SkillsTab.svelte';

  const knows = new HiroKnowsTabs();
  // The Skills tab shows the same person and character as the two tabs before it
  const skills = new PersonSkills(() => knows.who);
  const PERSON_TABS: readonly MemoriesTabPreference[] = ['about', 'short-term', 'skills'];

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

  onAddress(tabPrefs.followAddress);

  // The page's tabs, as the side menu has them (lib/shell/nav.ts); the Memories tab names its panel for screen readers
  const tabsShown = $derived(
    shownTabs<MemoriesTabPreference>(who.me, '/memories').map((t) =>
      t.id === 'memories' ? { ...t, htmlId: MEMORIES_A11Y.memoriesTab, ariaControls: MEMORIES_A11Y.memoriesPanel } : t
    )
  );
</script>

<section class={ADMIN_PAGE_MAX_W_WIDE}>
  <PageHeader title="Memories" description="Long-term agent memory (Graphiti facts) for the selected workspace.">
    {#snippet tabs()}
    <PageTabs
      label="Memories sections"
      tabs={tabsShown}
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
        <!-- A person's memories are kept per character: a choice only when the house has more than one, and may -->
        {#if isFeatureActive('characters') && (knows.characters.data?.length ?? 0) > 1}
          <OptionChips
            label="Character"
            value={knows.character}
            options={(knows.characters.data ?? []).map((c) => ({ id: c.id, label: c.name }))}
            onchange={(v) => (knows.pickedCharacter = v)}
          />
        {/if}
      </FilterBar>
    {/if}
  </PageHeader>

  {#if tabPrefs.activeTab === 'graph' && graphError}
    <Notice message={graphError} />
  {/if}

  <!-- The table stays mounted while the Graph tab shows, so going back keeps its rows (it owns its controller). -->
  <MemoriesPanel source={adminMemorySource} hidden={tabPrefs.activeTab !== 'memories'} />
  {#if tabPrefs.activeTab === 'graph'}
    <!-- On a phone the graph's bar (its filters, then what it shows and the search) wraps: on one line it ran past the
         screen. The bar is the kit's; the rule stays here. -->
    <div class="contents max-md:[&>div>div:first-child]:flex-wrap max-md:[&>div>div:first-child>div]:w-full max-md:[&>div>div:first-child>div]:flex-none max-md:[&>div>div:first-child>div]:flex-wrap">
      <GraphPanel
        {graph}
        overlayOpen={chatOverlay.open}
        emptyMessage="No graph yet — build it from the Add tab (enable “build entity graph”)."
      />
    </div>
  {:else if tabPrefs.activeTab === 'about'}
    <UserDataTab c={knows} />
  {:else if tabPrefs.activeTab === 'short-term'}
    <ShortTermTab c={knows} />
  {:else if tabPrefs.activeTab === 'skills'}
    <SkillsTab c={skills} />
  {/if}
</section>
