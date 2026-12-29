<script lang="ts">
  // Catalog → Providers: a sub-tab each for the cloud providers (a key), the local servers and the plan tools, each its
  // own table over the same kind of row. The page reads them again by itself; the dialogs and the choices stay as left.
  // Built from: the kit's Subtabs, Panel, Segmented, ResourceView, TableShell, SortHead and StatusDot, and shadcn-svelte's
  // Button.
  import { Plus, RefreshCw, Search, Settings2 } from '@lucide/svelte';
  import { untrack } from 'svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import Panel from '$kit/ui/panel.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import SortHead from '$kit/ui/sort-head.svelte';
  import StatusDot from '$kit/ui/status-dot.svelte';
  import SubtabButton from '$kit/ui/subtab-button.svelte';
  import Subtabs from '$kit/ui/subtabs.svelte';
  import TableShell from '$kit/ui/table-shell.svelte';
  import ProviderLogo from '$lib/catalog/provider-logo.svelte';
  import type { CatalogTabPreference } from '$lib/preferences/keys';
  import { ADMIN_TABLE_HEAD } from '$lib/styling/admin-tokens';
  import { cn } from '$lib/utils';
  import LocalServerDialog from '../ai/LocalServerDialog.svelte';
  import PlanToolDialog from '../ai/PlanToolDialog.svelte';
  import type { AiController } from '../ai/ai-controller.svelte';
  import { modelKindUiForRow } from '../shared/catalog-filter-ui';
  import ProviderFreeOffersBadge from '../shared/ProviderFreeOffersBadge.svelte';
  import type { CatalogController } from '../state/catalog-controller.svelte';
  import EnvKeysDialog from './EnvKeysDialog.svelte';
  import ProviderDialog from './ProviderDialog.svelte';
  import { inUse, updatedText, type ProviderTab } from './provider-rows';
  import { ProvidersPage } from './providers-page.svelte';

  type Sub = Extract<CatalogTabPreference, 'providers' | 'providers-local' | 'providers-plan'>;
  type Props = { ctrl: CatalogController; ai: AiController; active: Sub; onSelect: (id: Sub) => void };
  let { ctrl, ai, active, onSelect }: Props = $props();

  const p = untrack(() => new ProvidersPage(ctrl, ai));
  const SUBS: { id: Sub; tab: ProviderTab; label: string }[] = [
    { id: 'providers', tab: 'cloud', label: 'Cloud' },
    { id: 'providers-plan', tab: 'plan', label: 'Plan' },
    { id: 'providers-local', tab: 'local', label: 'Local' }
  ];
  const sub = $derived(SUBS.find((s) => s.id === active) ?? SUBS[0]);
  const rows = $derived(p.shown(sub.tab));
  const all = $derived(p.of(sub.tab));

  /** The recommended models opened past their first. */
  let whole = $state<Record<string, boolean>>({});

  // The catalog's own rows and what is connected both have to be read before a row can be true
  const loading = $derived(ctrl.providersLoading || ctrl.activeProvidersStore.loading);
  const error = $derived(ctrl.providersError ?? ctrl.activeProvidersStore.error ?? '');
  const ready = $derived(ctrl.providers.length > 0 && ctrl.activeProvidersStore.resolved);
  const view = $derived({ data: ready ? rows : null, error, loading, reload: () => ctrl.retryProviders() });
  const CELL = 'px-3 py-3 align-middle';
</script>

<div class="grid gap-4 max-md:grid-cols-1">
  <!-- The tabs are drawn here, not from Subtabs' list, which has no place for the warning dot -->
  <Subtabs ariaLabel="Providers sections" tabs={[]} active={sub.id} {onSelect}>
    {#snippet extraTabs()}
      {#each SUBS as s (s.id)}
        <SubtabButton value={s.id} label={s.label}>
          <span class="inline-flex items-center gap-1.5">
            <span>{s.label}<span class="ml-1 font-normal text-muted-foreground/70">({p.shown(s.tab).length})</span></span>
            {#if p.failing(s.tab)}<StatusDot tone="warn" label="Something here needs a look" />{/if}
          </span>
        </SubtabButton>
      {/each}
    {/snippet}
  </Subtabs>

  <Panel title="{sub.label} providers">
    {#snippet actions()}
      <Segmented
        size="sm"
        label="Which providers"
        value={p.show}
        onchange={(v) => (p.show = v)}
        options={[
          { value: 'connected', label: 'Connected', count: all.filter(inUse).length },
          { value: 'all', label: 'All', count: all.length }
        ]}
      />
      {#if sub.tab === 'cloud'}
        <Button variant="outline" onclick={() => void p.scan()}><Search size={15} /> Scan environment</Button>
        <Button disabled={!all.length} onclick={p.add}><Plus size={15} /> Add provider</Button>
      {/if}
      <Button variant="outline" disabled={ctrl.catalogReloadBusy} onclick={() => void ctrl.reloadBundledCatalog()}>
        <RefreshCw size={15} class={cn(ctrl.catalogReloadBusy && 'animate-spin')} /> Reload catalog
      </Button>
    {/snippet}

    <ResourceView resource={view} loadingLabel="Loading providers…" errorTitle="Could not load providers" empty={(d) => d.length === 0} quiet>
      {#snippet emptyState()}
        <EmptyState message={all.length ? 'None connected' : 'No providers'}>
          {#snippet actions()}
            {#if all.length}<Button size="sm" variant="outline" onclick={() => (p.show = 'all')}>Show all {all.length}</Button>{/if}
          {/snippet}
        </EmptyState>
      {/snippet}
      {#snippet children(shown)}
        <TableShell stickyHead>
          <thead class={ADMIN_TABLE_HEAD}>
            <tr>
              <SortHead key="provider" sorter={p.sorter}>Provider</SortHead>
              <SortHead key="models" sorter={p.sorter} class="text-center">Models</SortHead>
              <th class="px-3 py-2 text-left max-md:hidden">Kinds</th>
              <th class="px-3 py-2 text-left max-lg:hidden">Recommended models</th>
              <SortHead key="updated" sorter={p.sorter} class="max-md:hidden">Updated</SortHead>
              <th class="px-3 py-2"><span class="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {#each shown as row (row.id)}
              <tr class="border-t">
                <td class={cn(CELL, 'min-w-0')}>
                  <div class="flex items-center gap-3">
                    <ProviderLogo id={row.id} class="size-6" />
                    <div class="min-w-0">
                      <div class="flex items-center gap-1">
                        {#if row.tab === 'cloud'}
                          <Button
                            variant="link"
                            size="inline"
                            class="min-w-0 justify-start font-semibold"
                            title="Its models"
                            onclick={() => void ctrl.openModelsForProvider(row.id)}
                          >
                            <span class="truncate">{row.name}</span>
                          </Button>
                        {:else}
                          <span class="truncate text-sm font-semibold">{row.name}</span>
                        {/if}
                        <ProviderFreeOffersBadge providerDisplayName={row.name} offers={row.offers} />
                      </div>
                      <span class="flex items-center gap-1.5 text-xs text-muted-foreground" title={row.status.title}>
                        <StatusDot tone={row.status.tone} />{row.status.words}
                      </span>
                    </div>
                  </div>
                </td>
                <td class={cn(CELL, 'text-center text-sm tabular-nums')}>{row.models ?? '—'}</td>
                <td class={cn(CELL, 'max-md:hidden')}>
                  <div class="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
                    {#each row.kinds as kind (kind)}
                      {@const ui = modelKindUiForRow(kind)}
                      <span class="inline-flex items-center gap-1 whitespace-nowrap" title={ui.title}><ui.Icon size={13} />{ui.short}</span>
                    {:else}
                      —
                    {/each}
                  </div>
                </td>
                <td class={cn(CELL, 'min-w-0 max-lg:hidden')}>
                  {#each whole[row.id] ? row.recommended : row.recommended.slice(0, 1) as model (model.kind)}
                    <span class="block text-sm" title={model.id}>
                      <span class="text-muted-foreground">{model.kind === 'loaded' ? 'Loaded' : modelKindUiForRow(model.kind).short}:</span>
                      {model.name}
                    </span>
                  {:else}
                    <span class="text-xs text-muted-foreground">—</span>
                  {/each}
                  {#if row.recommended.length > 1}
                    <Button variant="link" size="sm" class="h-auto px-0 text-xs" onclick={() => (whole[row.id] = !whole[row.id])}>
                      {whole[row.id] ? 'Show less' : `+${row.recommended.length - 1} more`}
                    </Button>
                  {/if}
                </td>
                <td class={cn(CELL, 'text-xs whitespace-nowrap text-muted-foreground max-md:hidden')}>{updatedText(row.updatedAt)}</td>
                <td class={cn(CELL, 'text-right')}>
                  {#if row.dialog === 'key' && !row.connected}
                    <Button size="sm" variant="outline" onclick={() => p.open(row)}><Plus size={13} /> Add</Button>
                  {:else if row.dialog}
                    <Button size="sm" variant="outline" onclick={() => p.open(row)}><Settings2 size={13} /> Manage</Button>
                  {/if}
                </td>
              </tr>
            {/each}
          </tbody>
        </TableShell>
      {/snippet}
    </ResourceView>
  </Panel>
</div>

<ProviderDialog {p} />
<EnvKeysDialog {p} />
<LocalServerDialog {ai} />
<PlanToolDialog {ai} />
