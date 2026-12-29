<script lang="ts">
  /**
   * The editor of an embedding, a reranker, a decision or a transcription profile, shaped like the voice profile editor with fewer fields: Name;
   * the Model (the settings' provider → model picker, over the catalog's embedding or rerank models and the local
   * ones, with a local model's download under it); for a local reranker where it runs; and for transcription the languages to expect. An embedder whose data is
   * indexed keeps its model (the server refuses the change too). Saved through the preferences API.
   */
  import { Lock } from '@lucide/svelte';
  import { Action } from '$kit/state/action.svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import * as Dialog from '$kit/components/ui/dialog/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import Field from '$kit/ui/field.svelte';
  import DailyLimitField from '$lib/catalog/DailyLimitField.svelte';
  import { DAILY_LIMIT_DEFAULT, dailyLimitProblem } from '$lib/catalog/daily-limit';
  import Notice from '$kit/ui/notice.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import Section from '$kit/ui/section.svelte';
  import SingleModelPicker from '$lib/features/preferences/SingleModelPicker.svelte';
  import RemovableChip from '$lib/components/page/RemovableChip.svelte';
  import PrefModelDownload from '$lib/features/preferences/widgets/PrefModelDownload.svelte';
  import { retrieval as ctrl, type RetrievalFields, type RetrievalKind, type RetrievalProfile } from './retrieval-controller.svelte';

  let {
    open = $bindable(false),
    kind,
    profile,
    copyOf = null
  }: { open?: boolean; kind: RetrievalKind; profile: RetrievalProfile | null; copyOf?: RetrievalProfile | null } = $props();

  const uid = $props.id();
  const WORDS = {
    embedding: {
      new: 'New embedding profile',
      placeholder: 'e.g. Memory embedder',
      label: 'Embedding model',
      hint: 'Turns text into vectors. Cloud models need the provider’s key; local models must be downloaded first.',
      noProviders: 'No embedding providers in catalog.',
      noModels: 'No embedding models for this provider.'
    },
    reranker: {
      new: 'New reranker profile',
      placeholder: 'e.g. Memory reranker',
      label: 'Reranking model',
      hint: 'Orders search results by relevance. Cloud models need the provider’s key; local models must be downloaded first.',
      noProviders: 'No reranker providers.',
      noModels: 'No reranker models for this provider.'
    },
    decision: {
      new: 'New decision profile',
      placeholder: 'e.g. Feeling picker',
      label: 'Decision model',
      hint: 'Answers with a probability for every option. Cloud models need the provider’s key; a home server’s must be pulled there first.',
      noProviders: 'No decision providers.',
      noModels: 'No decision models for this provider.'
    },
    listen: {
      new: 'New transcription profile',
      placeholder: 'e.g. Voice messages',
      label: 'Transcription model',
      hint: 'Turns voice messages into text. Cloud models need the provider’s key.',
      noProviders: 'No speech-to-text providers in catalog.',
      noModels: 'No speech-to-text models for this provider.'
    }
  } as const;
  const w = $derived(WORDS[kind]);
  const blank = (): RetrievalFields => ({
    label: WORDS[kind].new,
    model: '',
    device: null,
    languages: [],
    max_cost_day: DAILY_LIMIT_DEFAULT
  });
  const copied = (p: RetrievalProfile, label: string): RetrievalFields => ({
    label,
    model: p.model,
    device: p.device ?? null,
    languages: [...(p.languages ?? [])],
    max_cost_day: p.max_cost_day ?? null
  });
  let d = $state<RetrievalFields>(blank());
  const saving = new Action();
  $effect(() => {
    if (!open) return;
    saving.error = '';
    d = profile ? copied(profile, profile.label) : copyOf ? copied(copyOf, `${copyOf.label} (copy)`) : blank();
  });

  const model = $derived(d.model ? ctrl.model(kind, d.model) : undefined);
  const picked = $derived(d.languages ?? []);
  const usedBy = $derived(profile ? ctrl.usedByLine(kind, profile.id) : '');
  const lock = $derived(profile ? ctrl.lockOf(kind, profile.id) : undefined);
  const dirty = $derived(
    !profile || d.label !== profile.label || d.model !== profile.model || (d.device ?? null) !== (profile.device ?? null) ||
      (d.max_cost_day ?? null) !== (profile.max_cost_day ?? null) || picked.join() !== (profile.languages ?? []).join()
  );

  async function save() {
    await saving.run(async () => {
      await ctrl.save(kind, profile?.id ?? null, { ...d, label: d.label.trim() });
      open = false;
    });
  }
</script>

<Dialog.Root bind:open>
  <Dialog.Content class="max-h-[calc(100vh-2rem)] overflow-y-auto sm:max-w-2xl">
    <Dialog.Header>
      <Dialog.Title class="flex items-center gap-2">
        {profile ? `Edit ${d.label || 'Untitled'}` : w.new}
        {#if !profile}<Badge variant="outline">New</Badge>{:else if dirty}<Badge variant="outline">Unsaved</Badge>{/if}
      </Dialog.Title>
      <Dialog.Description>
        {usedBy ? `Used by ${usedBy}.` : 'Nothing uses this profile yet.'}
      </Dialog.Description>
    </Dialog.Header>

    <div class="grid content-start gap-4">
      <Field label="Name" for="{uid}-name"><Input id="{uid}-name" bind:value={d.label} maxlength={80} placeholder={w.placeholder} /></Field>

      <Section title="Model">
        <!-- The same provider → model picker as the other model settings, over the catalog's models of this kind
             and the local ones. -->
        <SingleModelPicker
          embedded
          label={w.label}
          hint={w.hint}
          selectedId={d.model || null}
          catalogModels={kind === 'embedding'
            ? ctrl.catalog.embeddingOptions
            : kind === 'reranker'
              ? ctrl.catalog.rerankPickerOptions
              : kind === 'listen'
                ? ctrl.catalog.sttOptions
                : ctrl.catalog.decisionOptions}
          catalogLoaded={ctrl.catalog.loaded}
          catalogAllProviders={ctrl.catalog.catalogAllProviders}
          workspaceActiveProvidersResolved={ctrl.catalog.activeProvidersStore.resolved}
          workspaceActiveProviderIds={kind === 'embedding'
            ? ctrl.catalog.activeProvidersStore.embeddingActiveProviderIds
            : kind === 'reranker'
              ? ctrl.catalog.activeProvidersStore.rerankActiveProviderIds
              : kind === 'listen'
                ? ctrl.catalog.activeProvidersStore.sttActiveProviderIds
                : ctrl.catalog.activeProvidersStore.decisionActiveProviderIds}
          busy={!!lock || saving.busy}
          emptyProviders={w.noProviders}
          emptyModelsForProvider={w.noModels}
          emptyText="No model picked yet."
          clearTitle="Clear the model"
          onSelect={(id) => (d.model = id ?? '')}
        />
        {#if kind === 'embedding' || kind === 'reranker'}
          <PrefModelDownload ctrl={ctrl.downloads} kind={kind === 'embedding' ? 'embedder' : 'reranker'} modelId={d.model} />
        {/if}
        {#if lock}
          <p class="flex items-start gap-1.5 text-sm text-muted-foreground"><Lock size={14} class="mt-0.5 shrink-0" /> {lock}</p>
        {/if}
        {#if kind === 'embedding' && model?.dims}
          <p class="text-xs text-muted-foreground">{model.dims} dimensions per vector.</p>
        {/if}
      </Section>

      {#if kind === 'reranker' && model?.local}
        <Section title="Running it here">
          <Field label="Device" hint="Where the model runs on this computer.">
            <PickSelect
              class="h-9 w-full text-sm sm:w-1/2"
              label="Device"
              value={d.device ?? ''}
              options={[
                { value: '', label: 'The best one found' },
                { value: 'cpu', label: 'CPU' },
                { value: 'cuda', label: 'GPU (CUDA)' }
              ]}
              onchange={(v) => (d.device = v || null)}
            />
          </Field>
        </Section>
      {/if}

      {#if kind === 'listen'}
        <Field label="Languages" help="The languages spoken in voice messages.">
          <div class="flex flex-wrap items-center gap-1.5">
            {#each picked as code (code)}
              <RemovableChip label={ctrl.languageName(code)} onremove={() => (d.languages = picked.filter((l) => l !== code))} />
            {/each}
            {#if picked.length < 20}
              <PickSelect
                value=""
                options={ctrl.languages.filter((l) => !picked.includes(l.code)).map((l) => ({ value: l.code, label: l.name }))}
                onchange={(v) => (d.languages = [...picked, v])}
                placeholder="Add a language"
                label="a language"
                class="h-7 w-40 text-xs"
              />
            {/if}
          </div>
        </Field>
      {/if}

      <DailyLimitField
        id="{uid}-cost"
        bind:value={d.max_cost_day}
        hint={model?.local ? 'A model on this machine is free.' : "Past it, this profile's calls are refused until midnight."}
      />
    </div>

    {#if saving.error}<Notice message={saving.error} />{/if}

    <Dialog.Footer>
      <Button variant="outline" onclick={() => (open = false)}>Cancel</Button>
      <Button onclick={save} disabled={saving.busy || !d.label.trim() || !d.model || !!dailyLimitProblem(d.max_cost_day) || !dirty}>Save</Button>
    </Dialog.Footer>
  </Dialog.Content>
</Dialog.Root>
