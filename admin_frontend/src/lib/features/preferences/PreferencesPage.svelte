<script lang="ts">
  import { browser } from '$app/environment';
  import { afterNavigate } from '$app/navigation';
  import { page } from '$app/state';
  import { onMount, setContext, tick } from 'svelte';
  import { ChevronsDownUp, ChevronsUpDown, Eye, EyeOff, Palette, RotateCcw, Save } from '@lucide/svelte';
  import PageHeader from '$kit/ui/page-header.svelte';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import StickyBar from '$kit/ui/sticky-bar.svelte';
  import Subtabs from '$kit/ui/subtabs.svelte';
  import {
    COLLAPSIBLE_SECTION_REGISTRY,
    createCollapsibleSectionRegistry
  } from '$kit/ui/collapsible-registry.svelte';
  import type { SubtabDescriptor } from '$kit/ui/subtabs-types';
  import { Button } from '$kit/components/ui/button/index.js';
  import PrefManifestTab from '$lib/features/preferences/widgets/manifest/PrefManifestTab.svelte';
  import {
    PREFERENCE_TAB_IDS,
    PREFERENCE_TAB_PANEL_IDS,
    PREFERENCE_TABLIST_LABEL,
    PREFERENCE_TAB_REGISTRY,
    VISIBLE_PREFERENCE_TABS,
    type PreferenceTabId
  } from '$lib/features/preferences/shared/preferences-tabs';
  import {
    createAdvancedVisibility,
    provideAdvancedVisibility
  } from '$lib/features/preferences/shared/preferences-advanced.svelte';
  import { createPreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { createPreferencesSearch } from '$lib/features/preferences/state/preferences-search.svelte';
  import PrefSearchBox from '$lib/features/preferences/widgets/PrefSearchBox.svelte';
  import type { PrefSearchEntry } from '$lib/features/preferences/shared/preferences-search-index';
  import { getPreferenceByPath } from '$lib/features/preferences/state/preferences-edits';
  import { createPreferencesTabPreferences } from '$lib/preferences/preferences-tab-preferences.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import Loading from '$kit/ui/loading.svelte';
  import UnsavedPreferencesDialog from '$lib/features/preferences/widgets/UnsavedPreferencesDialog.svelte';
  import { toast } from '$kit/ui/toast.svelte';
  // mockup (Hiro Row 1 - Mind A): the "Reminders and limits" tab, drawn beside the real tabs from mock values.
  import MindSettingsMock from '$lib/features/preferences/sections/mind/MindSettingsMock.svelte';

  const ctrl = createPreferencesController(toast.show);
  // Global "show advanced" toggle, shared with every field gate via context (session-persisted).
  const advancedVis = createAdvancedVisibility();
  provideAdvancedVisibility(advancedVis);
  const tabPrefs = createPreferencesTabPreferences();
  const sectionRegistry = createCollapsibleSectionRegistry();
  setContext(COLLAPSIBLE_SECTION_REGISTRY, sectionRegistry);
  // Settings search — data-driven (schema titles + tab map), so per-tab counts cover every tab while
  // only the active one is mounted. Clean-only: cleared + disabled while there are unsaved edits.
  const search = createPreferencesSearch(() => ctrl.fieldSchema);

  // Current value of a matched field, formatted for the dropdown's second line. Unset / blank / a
  // non-scalar (prompt libraries, profile dicts) → "--".
  function searchValueFor(entry: PrefSearchEntry): string {
    if (!ctrl.draft) return '--';
    const value = getPreferenceByPath(ctrl.draft, entry.path);
    if (value === null || value === undefined || value === '') return '--';
    if (typeof value === 'boolean') return value ? 'On' : 'Off';
    if (typeof value === 'number') return String(value);
    if (typeof value === 'string') return value;
    return '--';
  }

  if (browser) {
    tabPrefs.bootstrap();
  }

  afterNavigate(() => {
    if (!browser) return;
    tabPrefs.initialize();
  });

  // Per-tab result counts appear in the tab strip while a search is active (e.g. "Memory (3)").
  // mockup: the "Reminders and limits" tab is not one of the real tabs yet; it is shown while this is on.
  let mindTab = $state(browser && page.url.searchParams.get('tab') === 'reminders');

  const subtabDescriptors = $derived<readonly SubtabDescriptor<PreferenceTabId | 'reminders'>[]>([
    ...VISIBLE_PREFERENCE_TABS.map((tab) => ({
      id: tab.id,
      label: tab.label,
      htmlId: PREFERENCE_TAB_IDS[tab.id],
      ariaControls: PREFERENCE_TAB_PANEL_IDS[tab.id],
      // Only show a count for tabs that actually have matches (no "(0)"), in highlight yellow.
      count: search.active ? search.countsByTab[tab.id] || undefined : undefined,
      countClass: 'ml-1 font-semibold text-[#eab308]'
    })),
    { id: 'reminders' as const, label: 'Reminders and limits' }
  ]);

  // The active tab's registry descriptor (every tab is manifest-driven, rendered via PrefManifestTab).
  // Only the active tab mounts, so this resolves to at most one descriptor.
  const activeManifestTab = $derived(
    PREFERENCE_TAB_REGISTRY.find((tab) => tab.id === tabPrefs.activeTab)
  );

  async function switchTab(tab: PreferenceTabId | 'reminders') {
    if (tab === 'reminders') {
      mindTab = true;
      return;
    }
    mindTab = false;
    if (tab === tabPrefs.activeTab) return;
    if (ctrl.dirty) {
      if (!(await ctrl.unsaved.confirmDiscard())) return;
      ctrl.abandonDraft();
    }
    await tabPrefs.setActiveTab(tab);
  }

  function discardUnsavedChanges() {
    ctrl.abandonDraft();
    ctrl.unsaved.confirmUnsavedModalDiscard();
  }

  onMount(() => {
    void ctrl.loadAll();
  });

  // Unsaved-guard `goto` can change `?tab=` without remounting; URL param wins over session.
  $effect(() => {
    page.url.searchParams.get('tab');
    tabPrefs.syncActiveTabFromUrl();
  });

  // Search is clean-only: drop the query the moment edits make the page dirty (the box also disables).
  $effect(() => {
    if (ctrl.dirty && search.query) search.clear();
  });

  // Jump to the active match whenever it changes (typing picks the first match; arrows step through).
  // Reads `activeMatch` synchronously so the effect tracks it, then performs the DOM-side jump. The
  // path guard avoids re-scrolling when narrowing the query keeps the same top match.
  let lastNavPath: string | null = null;
  $effect(() => {
    const match = search.activeMatch;
    if (!match) {
      lastNavPath = null;
      return;
    }
    if (match.path === lastNavPath) return;
    lastNavPath = match.path;
    void navigateToMatch(match);
  });

  // Persistent highlight on EVERY match in the mounted tab (a stronger marker on the active one),
  // so all matching fields stay visibly marked while searching — not just a transient flash on the
  // one you jumped to. Only the active tab is mounted, so only its matches are tagged here; the
  // others are surfaced by the per-tab count badges and get tagged when you arrow into that tab.
  // Re-runs after the DOM settles whenever the match set, active match, tab, or reveal state changes.
  function markMatches() {
    if (!browser) return;
    const paths = new Set(search.matches.map((m) => m.path));
    const active = search.activeMatch?.path ?? null;
    for (const el of document.querySelectorAll<HTMLElement>('[data-field-anchor]')) {
      const path = el.getAttribute('data-field-anchor');
      el.classList.toggle('pref-search-match', !!path && paths.has(path));
      el.classList.toggle('pref-search-active', path === active);
    }
  }

  $effect(() => {
    // Track the inputs that change which matches are visible/marked.
    search.matches;
    search.activeMatch;
    tabPrefs.activeTab;
    advancedVis.showAdvanced;
    sectionRegistry.anyExpanded;
    if (!browser) return;
    void tick().then(markMatches);
  });

  let flashTimer: ReturnType<typeof setTimeout> | undefined;

  async function navigateToMatch(match: PrefSearchEntry) {
    if (!browser) return;
    // Reveal anything that would hide the target: advanced fields + collapsed sections.
    advancedVis.set(true);
    if (tabPrefs.activeTab !== match.tabId) {
      // Clean-only, so this never trips the unsaved-changes guard `switchTab` runs.
      await tabPrefs.setActiveTab(match.tabId);
    }
    await tick(); // let the (possibly newly mounted) tab + its section cards render
    sectionRegistry.expandAll();
    await tick(); // let expanded sections + advanced fields paint before we look them up
    const el = document.querySelector(`[data-field-anchor="${match.path}"]`);
    if (!el) return; // a control without a single anchor — the tab switch is enough
    el.scrollIntoView({ block: 'center' });
    document
      .querySelectorAll('.pref-search-hit')
      .forEach((node) => node.classList.remove('pref-search-hit'));
    el.classList.add('pref-search-hit');
    clearTimeout(flashTimer);
    flashTimer = setTimeout(() => el.classList.remove('pref-search-hit'), 1800);
  }
</script>

<svelte:head>
  <title>Settings - Hiro Admin</title>
</svelte:head>


<section class={ADMIN_PAGE_MAX_W}>
  <!-- UI kit: the look of HiroLeague and its apps is designed on the UI kit page; linked from Settings, where people look for it. -->
  <PageHeader title="Settings" description="Runtime settings are held in memory and persisted to preferences.json when saved.">
    {#snippet actions()}
      <Button variant="outline" size="sm" href="/ui-kit?tab=theme"><Palette />Look and theme</Button>
    {/snippet}
  </PageHeader>
  {#if !ctrl.error}
    <StickyBar class="-mx-4 border-b bg-background/85 px-4 backdrop-blur md:-mx-6 md:px-6">
      <Subtabs
        ariaLabel={PREFERENCE_TABLIST_LABEL}
        tabs={subtabDescriptors}
        active={mindTab ? 'reminders' : tabPrefs.activeTab}
        onSelect={(id) => {
          void switchTab(id);
        }}
      >
        {#snippet toolbar()}
          <div class="flex flex-wrap items-center gap-2 pb-1">
            {#if ctrl.dirty}
              <Button variant="outline" disabled={ctrl.busy} onclick={() => void ctrl.resetDraft()}>
                <RotateCcw size={16} /> Reset
              </Button>
              <Button disabled={!ctrl.canSave} onclick={() => void ctrl.savePreferences()}>
                <Save size={16} /> {ctrl.busy ? 'Saving...' : 'Save'}
              </Button>
            {/if}
            {#if ctrl.draft && !ctrl.loading}
              <PrefSearchBox
                query={search.query}
                disabled={ctrl.dirty}
                position={search.position}
                total={search.total}
                matches={search.matches}
                activePath={search.activeMatch?.path ?? null}
                valueFor={searchValueFor}
                onQuery={(next) => search.setQuery(next)}
                onPrev={search.prev}
                onNext={search.next}
                onPick={(index) => search.select(index)}
                onClear={search.clear}
              />
              <Button
                variant="ghost"
                size="icon"
                class="text-muted-foreground hover:text-foreground"
                type="button"
                aria-pressed={advancedVis.showAdvanced}
                aria-label={advancedVis.showAdvanced
                  ? 'Hide advanced settings'
                  : 'Show advanced settings'}
                title={advancedVis.showAdvanced ? 'Hide advanced settings' : 'Show advanced settings'}
                onclick={() => advancedVis.toggle()}
              >
                {#if advancedVis.showAdvanced}
                  <Eye size={17} strokeWidth={2} aria-hidden="true" />
                {:else}
                  <EyeOff size={17} strokeWidth={2} aria-hidden="true" />
                {/if}
              </Button>
              <Button
                variant="ghost"
                size="icon"
                class="text-muted-foreground hover:text-foreground"
                type="button"
                aria-label={sectionRegistry.anyExpanded
                  ? 'Collapse all preference sections'
                  : 'Expand all preference sections'}
                title={sectionRegistry.anyExpanded
                  ? 'Collapse all sections'
                  : 'Expand all sections'}
                onclick={() => sectionRegistry.toggleAll()}
              >
                {#if sectionRegistry.anyExpanded}
                  <ChevronsDownUp size={17} strokeWidth={2} aria-hidden="true" />
                {:else}
                  <ChevronsUpDown size={17} strokeWidth={2} aria-hidden="true" />
                {/if}
              </Button>
            {/if}
          </div>
        {/snippet}
      </Subtabs>
    </StickyBar>
  {/if}

  {#if mindTab}
    <MindSettingsMock showAdvanced={advancedVis.showAdvanced} />
  {:else if ctrl.loading}
    <Loading label="Loading preferences…" />
  {:else if ctrl.error}
    <Notice message={ctrl.error} class="p-4 text-sm" />
  {:else if ctrl.draft}
    {#if activeManifestTab}
      <PrefManifestTab {ctrl} tab={activeManifestTab} />
    {/if}
  {/if}
</section>

<UnsavedPreferencesDialog unsaved={ctrl.unsaved} onDiscard={discardUnsavedChanges} />

<style>
  /* Search highlights — a yellow "highlighter" look. Targets live in child section components, so
     the rules must be :global. `match` = persistent marker on every matching field (clearly visible
     border + tint); `active` = stronger marker on the current one; `hit` = transient glow pulse on
     each jump. Ordered so `active` wins over `match`. Yellow (#facc15/#eab308) reads as a highlight
     and works translucent over both light and dark themes. */
  /* Persistent marker: highlight only the field NAME (a yellow marker behind the label text),
     not the whole field area. The kit Field's label (`data-slot='label'`) and `.pref-field-label` (the
     headings the model pickers and toggles draw themselves) are the field name. */
  :global([data-field-anchor].pref-search-match :is(.pref-field-label, [data-slot='label'])) {
    border-radius: 0.25rem;
    padding: 0.0625rem 0.3rem;
    background-color: color-mix(in oklab, #facc15 65%, transparent);
    color: #1a1500;
    -webkit-box-decoration-break: clone;
    box-decoration-break: clone;
  }
  /* Current result: just a simple border around the field — no background fill. */
  :global([data-field-anchor].pref-search-active) {
    border-radius: 0.5rem;
    outline: 2px solid #eab308;
    outline-offset: 4px;
  }
  /* Jump pulse: a brief glow on the name. */
  :global([data-field-anchor].pref-search-hit :is(.pref-field-label, [data-slot='label'])) {
    animation: pref-search-pulse 1.1s ease-out;
  }
  @keyframes pref-search-pulse {
    0% {
      box-shadow: 0 0 0 4px color-mix(in oklab, #facc15 70%, transparent);
    }
    100% {
      box-shadow: 0 0 0 4px transparent;
    }
  }
</style>
