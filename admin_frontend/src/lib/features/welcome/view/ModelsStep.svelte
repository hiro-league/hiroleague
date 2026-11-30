<script lang="ts">
  // The wizard's models screen: a provider and a model for each thing Hiro does, with Settings' own picker
  // (SingleModelPicker: the picked model's card, and its dialog with the providers on one side and the provider's
  // models on the other). Each one says how much it is needed (Required, Recommended, Optional) and what it gives or
  // what you go on without. The picks shown are the core's defaults from the providers chosen on the screen before.
  import { ArrowLeft, ArrowRight } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import Feedback from '$kit/ui/feedback.svelte';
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

  <Feedback action={wizard.saving} />

  <div class="flex gap-2">
    <Button variant="outline" disabled={wizard.saving.busy} onclick={wizard.back}><ArrowLeft size={15} /> Back</Button>
    <Button class="flex-1" disabled={!wizard.canSaveModels || wizard.saving.busy} onclick={() => void wizard.saveModels()}>
      {#if wizard.saving.busy}Saving…{:else}Save and continue <ArrowRight size={15} />{/if}
    </Button>
  </div>
</div>
