<script lang="ts">
  // The wizard's AI providers screen: which providers Hiro may use, as Catalog → Providers keeps them. The keys the
  // install found (its one scan, with the person's yes) are listed to tick, or Use all; nothing is scanned here. Add
  // provider is the Catalog page's own dialog. Each key is checked before the next screen.
  // Built from the Catalog's ActiveProvidersAddDialog, shadcn-svelte's Item and Checkbox, the kit's Feedback.
  import { ArrowRight, Plus, Trash2 } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Checkbox } from '$kit/components/ui/checkbox/index.js';
  import * as Item from '$kit/components/ui/item/index.js';
  import Feedback from '$kit/ui/feedback.svelte';
  import ActiveProvidersAddDialog from '$lib/catalog/active-providers/active-providers-add-dialog.svelte';
  import type { WelcomeWizard } from '../state/welcome-wizard.svelte';

  let { wizard }: { wizard: WelcomeWizard } = $props();
  const p = $derived(wizard.providers);
  const SOURCE = { kept: 'Saved', added: 'Added here', found: 'Found at install' } as const;
</script>

<div class="grid grid-cols-[minmax(0,1fr)] gap-4">
  <div class="flex flex-wrap items-center gap-2">
    <Button variant="outline" disabled={p.busy || !p.addable.length} onclick={p.openAdd}><Plus size={15} /> Add provider</Button>
    {#if p.foundUnused.length > 1}
      <Button variant="ghost" class="ml-auto" disabled={p.busy} onclick={p.useAll}>Use all</Button>
    {/if}
  </div>

  {#if p.rows.length}
    <Item.Group class="gap-1">
      {#each p.rows as row (row.id)}
        <Item.Root variant="outline" size="sm">
          {#if row.source === 'found'}
            <Item.Media>
              <Checkbox checked={row.used} disabled={p.busy} aria-label="Use {row.name}" onCheckedChange={(on) => p.tick(row.id, on === true)} />
            </Item.Media>
          {/if}
          <Item.Content>
            <Item.Title>{row.name}</Item.Title>
            <Item.Description>
              {#if row.source === 'kept'}
                Hiro has its key
              {:else if row.source === 'found'}
                Key found when Hiro was installed <span class="font-mono text-xs">({row.env})</span>
              {:else if row.env}
                Key added here. It replaces the one found at install <span class="font-mono text-xs">({row.env})</span>.
              {:else}
                Key added here
              {/if}
            </Item.Description>
            {#if p.errors[row.id]}<p class="text-xs text-destructive" role="alert">{p.errors[row.id]}</p>{/if}
          </Item.Content>
          <Item.Actions>
            <Badge variant="outline" class="text-muted-foreground">{SOURCE[row.source]}</Badge>
            {#if row.source === 'added'}
              <Button variant="ghost" size="icon" class="size-8 text-destructive hover:text-destructive" disabled={p.busy} aria-label="Remove {row.name}" title="Remove" onclick={() => p.remove(row.id)}>
                <Trash2 size={15} />
              </Button>
            {/if}
          </Item.Actions>
        </Item.Root>
      {/each}
    </Item.Group>
  {:else}
    <p class="rounded-lg border border-dashed px-3 py-4 text-center text-sm text-muted-foreground">
      No providers yet. Add a provider with its key.
    </p>
  {/if}

  <Feedback action={p.loading} />
  <Feedback action={p.checking} />
  <Feedback action={wizard.picking} />

  <Button disabled={p.busy || wizard.picking.busy || !p.inUse.length} onclick={() => void wizard.toModels()}>
    {#if p.checking.busy}Checking each key…{:else}Continue <ArrowRight size={15} />{/if}
  </Button>
</div>

<ActiveProvidersAddDialog
  open={p.addOpen}
  loading={false}
  busy={p.busy}
  addableProviders={p.addable}
  providerId={p.addForm.provider_id}
  apiKey={p.addForm.api_key}
  accountId={p.addForm.account_id}
  baseUrl={p.addForm.base_url}
  checking={p.endpointChecking}
  checkResult={p.endpointResult}
  onClose={p.closeAdd}
  onSubmit={p.submitAdd}
  onTest={() => void p.testEndpoint()}
  onProviderIdChange={p.pickAddProvider}
  providerNote={p.replaceNote}
  onApiKeyChange={(value) => (p.addForm = { ...p.addForm, api_key: value })}
  onAccountIdChange={(value) => (p.addForm = { ...p.addForm, account_id: value })}
  onBaseUrlChange={(value) => {
    p.addForm = { ...p.addForm, base_url: value };
    p.endpointResult = null;
  }}
/>
