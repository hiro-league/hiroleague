<script lang="ts">
  import { Button } from '$kit/components/ui/button/index.js';
  import * as Dialog from '$kit/components/ui/dialog/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import Field from '$kit/ui/field.svelte';
  import Loading from '$kit/ui/loading.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import type { AddableProviderRow } from '$lib/api/catalog';

  import type { ProviderCheckResult } from '$lib/api/catalog';

  type Props = {
    open: boolean;
    loading: boolean;
    busy: boolean;
    addableProviders: AddableProviderRow[];
    providerId: string;
    apiKey: string;
    accountId: string;
    baseUrl: string;
    checking: boolean;
    checkResult: ProviderCheckResult | null;
    onClose: () => void;
    onSubmit: () => void;
    onTest: () => void;
    onProviderIdChange: (value: string) => void;
    onApiKeyChange: (value: string) => void;
    onAccountIdChange: (value: string) => void;
    onBaseUrlChange: (value: string) => void;
    /** A line under the provider, for the one picked: e.g. that its new key replaces the one it has. */
    providerNote?: (providerId: string) => string;
  };

  let {
    open,
    loading,
    busy,
    addableProviders,
    providerId,
    apiKey,
    accountId,
    baseUrl,
    checking,
    checkResult,
    onClose,
    onSubmit,
    onTest,
    onProviderIdChange,
    onApiKeyChange,
    onAccountIdChange,
    onBaseUrlChange,
    providerNote
  }: Props = $props();
  const uid = $props.id();

  // Cataloged models not yet pulled on the probed server — surfaced with their `ollama pull` hint.
  const missingModels = $derived(
    (checkResult?.catalog_status ?? []).filter((m) => !m.pulled)
  );

  const selectedProvider = $derived(addableProviders.find((provider) => provider.id === providerId));
  // Local providers (Ollama, LM Studio) are configured by HTTP endpoint, not an API key.
  const isLocal = $derived(selectedProvider?.auth_method === 'local_endpoint');
  // Cloudflare-style vendors embed a non-secret account id in their REST URL.
  const requiresAccountId = $derived(selectedProvider?.requires_account_id ?? false);
  // Save gating differs by mode: local needs a base URL; cloud needs a key (+ account id if required).
  const canSave = $derived(
    !!providerId &&
      (isLocal
        ? !!baseUrl.trim()
        : !!apiKey.trim() && (!requiresAccountId || !!accountId.trim()))
  );
</script>

<Dialog.Root {open} onOpenChange={(next) => { if (!next) onClose(); }}>
  <Dialog.Content class="sm:max-w-md">
    <Dialog.Header>
      <Dialog.Title>Add provider</Dialog.Title>
    </Dialog.Header>
    {#if loading}
      <Loading label="Loading providers…" />
    {:else}
      <div class="grid gap-4">
        <Field label="Provider" for="{uid}-provider" hint={providerId ? providerNote?.(providerId) || undefined : undefined}>
          <PickSelect
            id="{uid}-provider"
            value={providerId}
            options={addableProviders.map((provider) => ({ value: provider.id, label: `${provider.display_name} (${provider.id})` }))}
            onchange={onProviderIdChange}
            label="Provider"
            class="h-8 w-full text-sm"
          />
        </Field>
        {#if isLocal}
          <Field
            label="Endpoint URL"
            for="{uid}-url"
            hint="HTTP base URL of the local server — no API key. Ollama defaults to http://localhost:11434."
          >
            <Input
              id="{uid}-url"
              type="text"
              value={baseUrl}
              oninput={(event) => onBaseUrlChange((event.currentTarget as HTMLInputElement).value)}
              placeholder="http://localhost:11434"
            />
          </Field>
          <div class="grid gap-2">
            <Button
              variant="outline"
              class="justify-self-start"
              disabled={busy || checking || !baseUrl.trim()}
              onclick={onTest}
            >
              {checking ? 'Testing…' : 'Test connection'}
            </Button>
            {#if checkResult}
              {#if checkResult.online}
                <p class="text-sm text-success">
                  ✅ Online — {checkResult.installed.length} model{checkResult.installed.length === 1
                    ? ''
                    : 's'} installed{checkResult.latency_ms != null
                    ? ` · ${checkResult.latency_ms} ms`
                    : ''}
                </p>
                {#if missingModels.length > 0}
                  <div class="rounded-md border border-warning/30 bg-warning/10 p-2 text-xs">
                    <p class="mb-1 font-medium text-warning">
                      Cataloged models not pulled yet:
                    </p>
                    <ul class="grid gap-1">
                      {#each missingModels as model}
                        <li>
                          <span class="text-muted-foreground">{model.name}</span>
                          {#if model.pull_cmd}
                            — <code class="rounded bg-muted px-1 py-0.5">{model.pull_cmd}</code>
                          {/if}
                        </li>
                      {/each}
                    </ul>
                  </div>
                {/if}
              {:else}
                <p class="text-sm text-destructive">
                  ❌ Offline{checkResult.error ? ` — ${checkResult.error}` : ''}
                </p>
              {/if}
            {/if}
          </div>
        {:else}
          <Field label="API key" for="{uid}-key">
            <Input
              id="{uid}-key"
              type="password"
              value={apiKey}
              oninput={(event) => onApiKeyChange((event.currentTarget as HTMLInputElement).value)}
              placeholder="Paste the provider API key"
            />
          </Field>
          {#if requiresAccountId}
            <Field
              label="Account ID"
              for="{uid}-account"
              hint="Non-secret vendor account identifier (part of the API URL) — e.g. the Cloudflare account id from the dashboard."
            >
              <Input
                id="{uid}-account"
                type="text"
                value={accountId}
                oninput={(event) => onAccountIdChange((event.currentTarget as HTMLInputElement).value)}
                placeholder="Paste the provider account id"
              />
            </Field>
          {/if}
        {/if}
      </div>
    {/if}
    <Dialog.Footer>
      <Button variant="outline" onclick={onClose}>Cancel</Button>
      <Button disabled={busy || !canSave} onclick={onSubmit}>Save</Button>
    </Dialog.Footer>
  </Dialog.Content>
</Dialog.Root>
