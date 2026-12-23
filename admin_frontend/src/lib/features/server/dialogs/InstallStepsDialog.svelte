<script lang="ts">
  // The current workspace's Install steps: the core's install steps, each checked now on this server, done or failed with what
  // to do (Onboarding, phase 2). They are read when the dialog opens. After a fix, Check again runs every check once more.
  import { RefreshCw } from '@lucide/svelte';
  import * as Dialog from '$kit/components/ui/dialog/index.js';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import StatusDot from '$kit/ui/status-dot.svelte';
  import { Resource } from '$kit/state/resource.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { getInstallSteps } from '$lib/api/install-steps';
  import { STEP_TONE, fixLine } from '../shared/install-steps';

  let { onclose }: { onclose: () => void } = $props();

  const steps = new Resource((signal) => getInstallSteps(signal));
  const counted = $derived(steps.data?.steps ?? []);
  const done = $derived(counted.filter((s) => s.state === 'done' || s.state === 'skipped').length);
</script>

<Dialog.Root open onOpenChange={(next) => { if (!next) onclose(); }}>
  <Dialog.Content class="sm:max-w-2xl">
    <Dialog.Header>
      <Dialog.Title>Install steps</Dialog.Title>
      <Dialog.Description>{steps.data ? `${done} of ${counted.length} done` : 'Checking each step…'}</Dialog.Description>
    </Dialog.Header>
    <div class="-mx-1 max-h-[60vh] overflow-y-auto px-1">
      <ResourceView resource={steps} loadingLabel="Checking each step…" errorTitle="Could not check the steps" quiet>
        {#snippet children(data)}
          <ol class="divide-y divide-border">
            {#each data.steps as step (step.id)}
              <li class="flex gap-3 py-3 first:pt-0 last:pb-0">
                <StatusDot tone={STEP_TONE[step.state]} size="md" class="mt-1.5" label={step.state.replace('_', ' ')} />
                <div class="min-w-0 flex-1">
                  <div class="flex flex-wrap items-baseline gap-x-2">
                    <span
                      class="font-medium"
                      class:text-muted-foreground={step.state === 'skipped' || step.state === 'not_run'}
                      >{step.number}. {step.title}</span
                    >
                    <span
                      class="text-sm"
                      class:text-destructive={step.state === 'failed'}
                      class:text-muted-foreground={step.state !== 'failed'}>{step.detail}</span
                    >
                  </div>
                  {#if step.state === 'failed' && step.fix}
                    <p class="mt-1 text-sm">
                      <span class="font-medium">What to do:</span>
                      {fixLine(step.fix)}
                    </p>
                  {/if}
                </div>
              </li>
            {/each}
          </ol>
        {/snippet}
      </ResourceView>
    </div>
    <Dialog.Footer>
      <Button variant="outline" disabled={steps.loading} onclick={() => void steps.reload()}>
        <RefreshCw size={15} class={steps.loading ? 'animate-spin' : ''} /> Check again
      </Button>
      <Button variant="outline" onclick={onclose}>Close</Button>
    </Dialog.Footer>
  </Dialog.Content>
</Dialog.Root>
