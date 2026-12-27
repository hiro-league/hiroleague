<script lang="ts">
  // The wizard's models screen: a provider and a model for each thing Hiro does, with Settings' own picker
  // (SingleModelPicker: the picked model's card, and its dialog with the providers on one side and the provider's
  // models on the other). Each one says how much it is needed (Required, Recommended, Optional) and what it gives or
  // what you go on without; and a voice, when there is one to pick. The picks shown are the core's defaults from the providers chosen on the screen before.
  import { ArrowLeft, ArrowRight } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import Feedback from '$kit/ui/feedback.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import SingleModelPicker from '$lib/features/preferences/SingleModelPicker.svelte';
  import { JOBS, LEVEL_WORD, modelsFor } from '../shared/ai-setup';
  import type { WelcomeWizard } from '../state/welcome-wizard.svelte';

  let { wizard }: { wizard: WelcomeWizard } = $props();
</script>

<div class="grid grid-cols-[minmax(0,1fr)] gap-4">
  {#each JOBS as job (job.key)}
    <SingleModelPicker
      label={job.label}
      hint={job.hint}
      selectedId={wizard.picks[job.key]}
      catalogModels={modelsFor(job, wizard.providers.catalogModels)}
      catalogLoaded
      catalogAllProviders={wizard.providers.catalogProviders}
      workspaceActiveProvidersResolved
      workspaceActiveProviderIds={wizard.activeProviderIds}
      busy={wizard.saving.busy || (job.key === 'memory' && wizard.memoryLocked)}
      emptyProviders="No provider has a model for this."
      emptyModelsForProvider="This provider has no model for this."
      emptyText={job.empty}
      clearTitle={job.level === 'needed' ? 'Clear' : 'Turn it off for now'}
      onSelect={(id) => wizard.pick(job.key, id)}
    >
      {#snippet toolbar()}
        <Badge variant={job.level === 'needed' ? 'secondary' : 'outline'} class={job.level === 'needed' ? '' : 'text-muted-foreground'}>{LEVEL_WORD[job.level]}</Badge>
      {/snippet}
    </SingleModelPicker>
  {/each}

  <!-- A voice is no model: picked by its name, when a provider in use can speak -->
  {#if wizard.voices.length > 0}
    <section class="grid gap-3 rounded-md border border-border/70 bg-background/45 p-4">
      <div class="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div class="grid min-w-0 gap-1">
          <h4 class="font-sans text-base font-semibold text-foreground">Hiro speaks with</h4>
          <p class="text-sm text-muted-foreground">Hiro answers in voice too. Without it, Hiro writes.</p>
        </div>
        <Badge variant="outline" class="shrink-0 text-muted-foreground">{LEVEL_WORD.optional}</Badge>
      </div>
      <PickSelect
        class="h-9 w-full"
        label="Hiro speaks with"
        value={wizard.voice}
        options={[{ value: '', label: 'Off for now: Hiro writes.' }, ...wizard.voices]}
        disabled={wizard.saving.busy}
        onchange={(voice) => (wizard.voice = voice)}
      />
    </section>
  {/if}

  <Feedback action={wizard.saving} />

  <div class="flex gap-2">
    <Button variant="outline" disabled={wizard.saving.busy} onclick={wizard.back}><ArrowLeft size={15} /> Back</Button>
    <Button class="flex-1" disabled={!wizard.canSaveModels || wizard.saving.busy} onclick={() => void wizard.saveModels()}>
      {#if wizard.saving.busy}Saving…{:else}Save and continue <ArrowRight size={15} />{/if}
    </Button>
  </div>
</div>
