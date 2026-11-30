<script lang="ts">
  // An app's settings: each of its setup items, required or optional (each says which), drawn from its fields with
  // the welcome wizard's own field piece; an upgrade's sheet shows only the new version's needed items, marked New.
  // An item set on the app's own page shows its link. An AI pick with nothing to pick yet (a review needs Claude Code
  // or Codex) lists the plan tools, each set up in the Catalog's own dialog.
  import { ExternalLink } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import Notice from '$kit/ui/notice.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import StatusDot from '$kit/ui/status-dot.svelte';
  import type { SetupItem } from '$lib/api/setup';
  import type { AiController } from '$lib/features/catalog/ai/ai-controller.svelte';
  import { planToolStatus } from '$lib/features/catalog/ai/ai-profile-rules';
  import SetupFieldInput from '$lib/features/setup/SetupFieldInput.svelte';
  import { needsPlanTool, type AppSetup } from '../../state/app-setup.svelte';

  let { setup, ai, pageOf }: { setup: AppSetup; ai: AiController; pageOf: (item: SetupItem) => string } = $props();

  const TONE = { ok: 'ok', warn: 'warn', off: 'off' } as const;
</script>

<ResourceView resource={setup.setup} loadingLabel="Asking {setup.row.label} what it needs…" errorTitle="Could not read its settings" quiet>
  {#snippet children()}
    {#if setup.source?.error}
      <Notice tone="warning" message={setup.source.error} />
    {:else if !setup.items.length}
      <p class="text-sm text-muted-foreground">{setup.row.label} needs nothing set.</p>
    {/if}
    <div class="grid gap-6">
      {#each setup.items as item (item.id)}
        <section class="grid gap-3" aria-label={item.title}>
          <SectionLabel level={3}>
            {item.title}
            {#snippet actions()}
              <!-- An upgrade's sheet: each item it shows is the new version's -->
              {#if setup.only}<Badge class="bg-primary/15 text-primary hover:bg-primary/15">New</Badge>{/if}
              <Badge variant={item.level === 'needed' ? 'secondary' : 'outline'}>{item.level === 'needed' ? 'Required' : 'Optional'}</Badge>
            {/snippet}
          </SectionLabel>
          {#if !item.fields.length}
            <a href={pageOf(item)} target="_blank" rel="noreferrer" class="inline-flex w-fit items-center gap-1 text-sm text-primary hover:underline">
              Set it in {setup.row.label} <ExternalLink size={12} />
            </a>
          {:else if needsPlanTool(item)}
            <!-- Nothing can read a folder yet: Claude Code and Codex, each installed and signed in here -->
            <ul class="divide-y rounded-md border">
              {#each ai.plans as tool (tool.id)}
                {@const status = planToolStatus(tool)}
                <li class="flex items-center justify-between gap-3 px-3 py-2.5">
                  <span class="flex items-center gap-2 text-sm font-medium">
                    <StatusDot tone={TONE[status.tone]} label={status.word} />
                    {tool.name}
                    <span class="text-xs font-normal text-muted-foreground">{status.word}</span>
                  </span>
                  <Button size="sm" variant="outline" onclick={() => ai.openProviderDialog(tool.id)}>Set up</Button>
                </li>
              {/each}
            </ul>
            {#each item.fields.filter((f) => f.hint) as f (f.key)}<p class="text-xs text-muted-foreground">{f.hint}</p>{/each}
          {:else}
            {#each item.fields as field (field.key)}
              <SetupFieldInput
                {field}
                values={setup.valuesOf(item)}
                onchange={(v) => setup.set(item, field.key, v)}
                error={setup.errors[item.id]?.[field.key]}
                disabled={setup.saving.busy}
              />
            {/each}
          {/if}
          {#if setup.errors[item.id]?.['']}<p class="text-sm text-destructive" role="alert">{setup.errors[item.id]['']}</p>{/if}
        </section>
      {/each}
    </div>
  {/snippet}
</ResourceView>
