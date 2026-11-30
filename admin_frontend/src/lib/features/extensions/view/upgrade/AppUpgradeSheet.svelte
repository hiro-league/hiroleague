<script lang="ts">
  // An app's upgrade sheet (Onboarding, phase 6): what's new, the upgrade's own steps, then what the new version adds
  // (its new asks to approve, its needed settings not done, each marked New), then the app opens. The setup sheet's
  // frame, lights and steps: the asks are the Permissions view's "New in this version", the settings its settings
  // step. A step with nothing isn't shown; closed before the end, the row's Set up holds what is left.
  import { onMount } from 'svelte';
  import { ArrowRight, ArrowUpCircle, ExternalLink, ShieldCheck } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import DetailSheet from '$kit/ui/detail-sheet.svelte';
  import Feedback from '$kit/ui/feedback.svelte';
  import Loading from '$kit/ui/loading.svelte';
  import { toast } from '$kit/ui/toast.svelte';
  import type { ExtensionRow, PackageOffer } from '$lib/api/extensions';
  import type { SetupItem } from '$lib/api/setup';
  import { createAiController } from '$lib/features/catalog/ai/ai-controller.svelte';
  import PlanToolDialog from '$lib/features/catalog/ai/PlanToolDialog.svelte';
  import WhatsNew from '$lib/features/setup/WhatsNew.svelte';
  import WizardSteps from '$lib/features/welcome/view/WizardSteps.svelte';
  import { carriedWords } from '../../shared/extension-rows';
  import { AppUpgrade } from '../../state/app-upgrade.svelte';
  import ExtensionApproval from '../ExtensionApproval.svelte';
  import SettingsStep from '../setup/SettingsStep.svelte';
  import UpgradeProgress from './UpgradeProgress.svelte';

  interface Props {
    row: ExtensionRow;
    offer: PackageOffer;
    /** The installed version, before the upgrade. */
    from: string;
    /** The install's step while it upgrades (the list's). */
    step: () => string;
    onclose: () => void;
    /** The list read again: once the upgrade ends, and after an approval. */
    changed: () => Promise<void>;
    titleOf: (name: string) => string;
    pageOf: (item: SetupItem) => string;
  }
  let { row, offer, from, step, onclose, changed, titleOf, pageOf }: Props = $props();

  // svelte-ignore state_referenced_locally (one sheet per upgrade: the page keys it by the package)
  const up = new AppUpgrade(() => row, offer, step, () => changed(), () => changed());
  // The plan tools only (Claude Code, Codex), as the setup sheet: a new item may pick a review's AI
  const ai = createAiController(toast.show, {
    providers: [],
    configuredWorkspaceProviderIds: new Set<string>(),
    activeProvidersStore: { resolved: true }
  });
  onMount(() => {
    void ai.reloadProviders();
    return () => {
      up.dispose();
      ai.dispose();
    };
  });

  const getOpen = () => true;
  const setOpen = (next: boolean) => {
    if (!next && !up.running) onclose();
  };
  const ended = $derived(!!up.state && !up.state.running);
  const upgraded = $derived(up.state?.outcome === 'upgraded');
</script>

<DetailSheet bind:open={getOpen, setOpen} wide class="data-[side=right]:sm:max-w-3xl" title="Upgrade {row.label}" description="{carriedWords(from)} → {carriedWords(offer.version)}">
  {#if !up.finished}<WizardSteps steps={up.steps} at={up.stepIndex} />{/if}

  {#if up.finished}
    <p class="font-sans text-sm text-success">{row.label} runs {carriedWords(offer.version)}.</p>
  {:else if up.at === 'new'}
    <WhatsNew notes={up.notes} />
  {:else if up.at === 'upgrade'}
    <UpgradeProgress state={up.state} reached={up.reached} error={up.error} label={row.label} from={carriedWords(from)} to={carriedWords(offer.version)} file={offer.file} />
    {#if up.settling}<Loading label="Asking {row.label} what it needs now…" />{/if}
  {:else if up.at === 'approve'}
    <ExtensionApproval sheet={up.setup.approval} label={row.label} {titleOf} />
  {:else}
    <SettingsStep setup={up.setup} {ai} {pageOf} />
  {/if}

  {#snippet actions()}
    {#if up.finished}
      <Button variant="outline" onclick={onclose}>Close</Button>
      {#if row.site}
        <Button href={row.site} target="_blank" rel="noreferrer">Open {row.label} <ExternalLink size={14} /></Button>
      {/if}
    {:else if up.at === 'new' || (up.at === 'upgrade' && !up.state)}
      <Button variant="outline" onclick={onclose}>Not now</Button>
      <Button onclick={() => void up.run()}><ArrowUpCircle size={15} /> Upgrade to {carriedWords(offer.version)}</Button>
    {:else if up.at === 'upgrade'}
      {#if ended && upgraded}
        <Button disabled={up.settling} onclick={up.next}>Continue <ArrowRight size={15} /></Button>
      {:else}
        <Button disabled={up.running} onclick={onclose}>Done</Button>
      {/if}
    {:else if up.at === 'approve'}
      <Feedback action={up.setup.approval.saving} />
      <Button variant="outline" onclick={onclose}>Later</Button>
      <Button disabled={up.setup.approval.saving.busy} onclick={() => void up.approve()}>
        <ShieldCheck size={15} /> Approve
      </Button>
    {:else}
      <Feedback action={up.setup.saving} />
      <Button variant="outline" onclick={onclose}>Later</Button>
      <Button disabled={up.setup.saving.busy || !up.setup.setup.data} onclick={() => void up.save()}>
        {up.setup.saving.busy ? 'Checking…' : 'Check and save'} <ArrowRight size={15} />
      </Button>
    {/if}
  {/snippet}
</DetailSheet>

<PlanToolDialog {ai} />
