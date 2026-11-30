<script lang="ts">
  // The first open (Onboarding, phase 4): where the install's one link lands, http://<core name>.local/welcome#<code>.
  // It shows alone, with no sign-in and no menu, until the core's needed items are done: about you, your AI providers,
  // the model for each thing Hiro does, say hi, then the dashboard. The frame is the sign-in page's (the logo, one card).
  import { onMount } from 'svelte';
  import { base } from '$app/paths';
  import * as Tooltip from '$kit/components/ui/tooltip/index.js';
  import Loading from '$kit/ui/loading.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import Feedback from '$kit/ui/feedback.svelte';
  import { WelcomeWizard } from './state/welcome-wizard.svelte';
  import HiStep from './view/HiStep.svelte';
  import ItemStep from './view/ItemStep.svelte';
  import LinkProblem from './view/LinkProblem.svelte';
  import ModelsStep from './view/ModelsStep.svelte';
  import ProvidersStep from './view/ProvidersStep.svelte';
  import WizardSteps from './view/WizardSteps.svelte';
  import { ArrowRight } from '@lucide/svelte';
  import WhatsNew from '$lib/features/setup/WhatsNew.svelte';
  import NewItemStep from './view/NewItemStep.svelte';
  import { carriedWords } from '$lib/features/extensions/shared/extension-rows';

  const wizard = new WelcomeWizard();
  // The code rides after #: read here, in the browser, and never sent in an address.
  onMount(() => void wizard.open(window.location.hash.slice(1)));
</script>

<svelte:head>
  <title>Welcome to HiroLeague</title>
</svelte:head>

<!-- The page shows outside the shell, whose menu gives its pages their tooltips: a field's "?" needs this one -->
<Tooltip.Provider>
<!-- Top-aligned, with the scrollbar's room kept: a field shown or hidden never moves the card -->
<div class="flex h-screen justify-center overflow-y-auto bg-background px-4 pt-[10vh] pb-8 [scrollbar-gutter:stable]">
  <div class="relative grid h-fit w-full max-w-lg grid-cols-[minmax(0,1fr)] gap-6 rounded-xl border bg-card p-8 shadow-sm">
    <div class="grid justify-items-center gap-2 text-center">
      <img src={`${base}/images/logo-only2.png`} alt="" class="size-12 object-contain" aria-hidden="true" />
      <h1 class="accent-text-gradient font-sans text-2xl font-semibold">
        {#if wizard.upgrade}HiroLeague {carriedWords(wizard.upgrade.version)}{:else}Welcome to HiroLeague{/if}
      </h1>
    </div>

    {#if wizard.opening === 'checking'}
      {#if wizard.opener.error}
        <Feedback action={wizard.opener} />
      {:else}
        <Loading label="Opening your link…" />
      {/if}
    {:else if wizard.opening === 'done'}
      <p class="text-center text-sm">Hiro is set up.</p>
      <Button href="{base}/" data-sveltekit-reload>Go to the dashboard</Button>
    {:else if wizard.opening !== 'good'}
      <LinkProblem problem={wizard.opening} />
    {:else}
      <WizardSteps steps={wizard.steps} at={wizard.stepIndex} />
      {#if wizard.at === 'owner' && wizard.owner}
        <ItemStep {wizard} item={wizard.owner} />
      {:else if wizard.at === 'providers'}
        <ProvidersStep {wizard} />
      {:else if wizard.at === 'models'}
        <ModelsStep {wizard} />
      {:else if wizard.at === 'hi'}
        <HiStep {wizard} />
      {:else if wizard.at === 'whatsnew' && wizard.upgrade}
        <!-- Onboarding, phase 6: after a core upgrade, what's new, then its new needed items -->
        <WhatsNew notes={wizard.upgrade.notes} />
        <Feedback action={wizard.filling} />
        <Button disabled={wizard.filling.busy} onclick={() => void wizard.readNews()}>Continue <ArrowRight size={15} /></Button>
      {:else if wizard.at === 'new-item' && wizard.newItem}
        {#key wizard.newItem.id}<NewItemStep {wizard} item={wizard.newItem} />{/key}
      {/if}
    {/if}
  </div>
</div>
</Tooltip.Provider>
