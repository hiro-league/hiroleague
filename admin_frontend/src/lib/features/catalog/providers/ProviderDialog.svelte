<script lang="ts">
  // A cloud provider: what is known of its key and how it connects; its key added, checked, replaced or removed.
  // Built from: shadcn-svelte's Dialog, Badge, Button and Input, the kit's Field, PickSelect, Notice and Feedback; the
  // same shape as the local servers' and the plan tools' dialogs.
  import { KeyRound, RefreshCw, Trash2 } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import * as Dialog from '$kit/components/ui/dialog/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import { dateTime } from '$kit/format/time';
  import Feedback from '$kit/ui/feedback.svelte';
  import Field from '$kit/ui/field.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import type { ProvidersPage } from './providers-page.svelte';

  let { p }: { p: ProvidersPage } = $props();
  const uid = $props.id();
  const row = $derived(p.dialogRow);
  const busy = $derived(p.work.busy);
  const env = $derived(p.dialogCatalog?.credential_env_keys ?? []);
  const BADGE = { ok: 'success', error: 'destructive', neutral: 'secondary', off: 'outline', warn: 'warning', info: 'secondary' } as const;
</script>

<Dialog.Root open={p.dialogOpen} onOpenChange={(next) => { if (!next) p.close(); }}>
  <Dialog.Content class="max-h-[calc(100vh-2rem)] overflow-y-auto sm:max-w-lg">
    {#if row}
      <Dialog.Header>
        <Dialog.Title class="flex items-center gap-2">
          {p.picking ? 'Add provider' : row.name}
          {#if p.dialogKey || !p.picking}<Badge variant={BADGE[row.status.tone]}>{row.status.words}</Badge>{/if}
        </Dialog.Title>
      </Dialog.Header>

      {#if p.picking}
        <Field label="Provider" for="{uid}-provider">
          <PickSelect
            id="{uid}-provider"
            value={p.dialogId}
            options={p.choices}
            text={row.name}
            onchange={p.pick}
            label="Provider"
            class="h-9 w-full text-sm"
          />
        </Field>
      {/if}

      <dl class="grid grid-cols-[10rem_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-sm max-sm:grid-cols-1 max-sm:gap-y-0.5">
        <dt class="text-muted-foreground">Connects with</dt>
        <dd>{p.needsAccount ? 'API key and account ID' : 'API key'}</dd>
        {#if env.length}
          <dt class="text-muted-foreground">Environment variable</dt>
          <dd class="font-mono text-xs leading-5 break-all">{env.join(', ')}</dd>
        {/if}
        {#if p.dialogKey}
          {#if p.dialogKey.key_ending}
            <dt class="text-muted-foreground">Key</dt>
            <dd class="font-mono text-xs leading-5" title="The key ends in {p.dialogKey.key_ending}">••••{p.dialogKey.key_ending}</dd>
          {/if}
          <dt class="text-muted-foreground">Key checked</dt>
          <dd>{p.dialogKey.key_checked_at ? dateTime(p.dialogKey.key_checked_at) : 'Never'}</dd>
        {/if}
      </dl>

      {#if p.entering}
        <form
          id="{uid}-form"
          class="grid gap-3"
          onsubmit={(event) => {
            event.preventDefault();
            if (p.canSave && !busy) void p.save();
          }}
        >
          <Field label={p.dialogKey ? 'New API key' : 'API key'} for="{uid}-key" error={p.work.error}>
            <Input id="{uid}-key" type="password" autocomplete="off" bind:value={p.apiKey} oninput={p.typed} disabled={busy} />
          </Field>
          {#if p.needsAccount}
            <Field label="Account ID" for="{uid}-account">
              <Input id="{uid}-account" autocomplete="off" bind:value={p.accountId} oninput={p.typed} disabled={busy} />
            </Field>
          {/if}
          {#if p.unclear}
            <Notice tone="warning" message={p.unclear}>
              {#snippet actions()}
                <Button type="button" size="sm" variant="outline" disabled={busy} onclick={() => void p.save(false)}>Save without checking</Button>
              {/snippet}
            </Notice>
          {/if}
        </form>
      {:else}
        <Feedback action={p.work} />
      {/if}

      <Dialog.Footer class="flex-wrap gap-2">
        {#if p.entering}
          <Button variant="outline" disabled={busy} onclick={p.dialogKey ? p.keepOld : p.close}>Cancel</Button>
          <Button type="submit" form="{uid}-form" disabled={busy || !p.canSave}>{busy ? 'Checking…' : 'Save'}</Button>
        {:else}
          <Button variant="ghost" class="text-destructive hover:text-destructive sm:mr-auto" disabled={busy} onclick={() => void p.remove()}>
            <Trash2 size={15} /> Remove
          </Button>
          {#if p.dialogKey?.key_status}
            <Button variant="outline" disabled={busy} onclick={() => void p.check()}>
              <RefreshCw size={15} class={busy ? 'animate-spin' : ''} /> {busy ? 'Checking…' : 'Check key'}
            </Button>
            <Button variant="outline" disabled={busy} onclick={p.replace}><KeyRound size={15} /> Replace key</Button>
          {/if}
        {/if}
      </Dialog.Footer>
    {/if}
  </Dialog.Content>
</Dialog.Root>
