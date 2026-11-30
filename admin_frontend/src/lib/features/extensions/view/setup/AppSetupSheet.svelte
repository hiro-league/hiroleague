<script lang="ts">
  // An app's setup sheet (Onboarding, phase 5): approve what it asks, its settings, who can use it, the steps' lights
  // across its top (the welcome wizard's), each step's answer in the footer. Approve is the Permissions tab's own view;
  // an app approved already shows what it may do and goes on. Claude Code and Codex are set up in the Catalog's own
  // dialog; when it closes, the settings are read again, so a tool just signed in is offered.
  import { onMount, untrack } from 'svelte';
  import { ArrowLeft, ArrowRight, ShieldCheck } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import DetailSheet from '$kit/ui/detail-sheet.svelte';
  import Feedback from '$kit/ui/feedback.svelte';
  import { toast } from '$kit/ui/toast.svelte';
  import type { ExtensionRow } from '$lib/api/extensions';
  import type { SetupItem } from '$lib/api/setup';
  import { createAiController } from '$lib/features/catalog/ai/ai-controller.svelte';
  import PlanToolDialog from '$lib/features/catalog/ai/PlanToolDialog.svelte';
  import WizardSteps from '$lib/features/welcome/view/WizardSteps.svelte';
  import { AppSetup } from '../../state/app-setup.svelte';
  import ExtensionApproval from '../ExtensionApproval.svelte';
  import SettingsStep from './SettingsStep.svelte';
  import WhoStep from './WhoStep.svelte';

  interface Props {
    row: ExtensionRow;
    onclose: () => void;
    /** The list read again after an approval. */
    changed: () => Promise<void>;
    /** Another app's title, by its name (for "Ask HomeHiro"). */
    titleOf: (name: string) => string;
    /** The app's page that sets an item in full. */
    pageOf: (item: SetupItem) => string;
  }
  let { row, onclose, changed, titleOf, pageOf }: Props = $props();

  const setup = new AppSetup(() => row, () => changed());
  // The plan tools only (Claude Code, Codex): the Catalog's controller, for its dialog; it reads no catalog here.
  const ai = createAiController(toast.show, {
    providers: [],
    configuredWorkspaceProviderIds: new Set<string>(),
    activeProvidersStore: { resolved: true }
  });
  onMount(() => {
    void ai.reloadProviders();
    return () => ai.dispose();
  });
  // A plan tool's dialog closed: its sign-in may have made a review profile possible, so the settings are read again
  let dialogWas = '';
  $effect(() => {
    const now = ai.dialogProviderId ?? '';
    untrack(() => {
      if (dialogWas && !now) void setup.setup.reload();
      dialogWas = now;
    });
  });

  const getOpen = () => true;
  const setOpen = (next: boolean) => {
    if (!next) onclose();
  };
  const step = $derived(setup.steps[setup.at].id);
  const waits = $derived(setup.approval.waits);

  async function approve() {
    await setup.approval.approve();
    if (!setup.approval.saving.error) setup.next();
  }

  async function finish() {
    await setup.saveWho();
    if (!setup.saving.error) onclose();
  }
</script>

<DetailSheet bind:open={getOpen, setOpen} wide class="data-[side=right]:sm:max-w-3xl" title="Set up {row.label}" description="App">
  <WizardSteps steps={[...setup.steps]} at={setup.at} />

  {#if step === 'approve'}
    <ExtensionApproval sheet={setup.approval} label={row.label} {titleOf} />
  {:else if step === 'settings'}
    <SettingsStep {setup} {ai} {pageOf} />
  {:else}
    <WhoStep {setup} />
  {/if}

  {#snippet actions()}
    {#if step === 'approve'}
      <Feedback action={setup.approval.saving} />
      {#if waits}
        <Button variant="outline" onclick={onclose}>Later</Button>
        <Button disabled={setup.approval.saving.busy || !setup.approval.approval} onclick={() => void approve()}>
          <ShieldCheck size={15} /> Approve {row.label}
        </Button>
      {:else}
        <Button disabled={!setup.approval.approval} onclick={setup.next}>Continue <ArrowRight size={15} /></Button>
      {/if}
    {:else if step === 'settings'}
      <Feedback action={setup.saving} />
      <Button disabled={setup.saving.busy || !setup.setup.data} onclick={() => void setup.checkAndSave()}>
        {setup.saving.busy ? 'Checking…' : 'Check and save'}
        <ArrowRight size={15} />
      </Button>
    {:else}
      <Feedback action={setup.saving} />
      <Button variant="outline" onclick={setup.back}><ArrowLeft size={15} /> Back</Button>
      <Button disabled={setup.saving.busy || !setup.access.data} onclick={() => void finish()}>
        {setup.saving.busy ? 'Saving…' : 'Save and finish'}
      </Button>
    {/if}
  {/snippet}
</DetailSheet>

<PlanToolDialog {ai} />
