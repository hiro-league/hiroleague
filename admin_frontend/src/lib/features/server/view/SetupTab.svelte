<script lang="ts">
  // The Server page's Setup tab: the core's install steps, each done or failed with what to do (Onboarding, phase 2).
  // mockup: mock data until Michel has reviewed it; then it reads the `install_steps` tool through an admin route.
  import { RefreshCw } from '@lucide/svelte';
  import Panel from '$kit/ui/panel.svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import StatusDot from '$kit/ui/status-dot.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { MOCK_INSTALL_STEPS, STEP_TONE, type InstallStep } from '../shared/install-steps';

  const steps: InstallStep[] = MOCK_INSTALL_STEPS; // mockup
  const done = $derived(steps.filter((s) => s.state === 'done' || s.state === 'skipped').length);
</script>

<Panel title="Install steps" description={`${done} of ${steps.length} done`}>
  {#snippet actions()}
    <MockupBadge title="A mockup: the steps are made up; it will check this server's own" />
    <Button
      class="size-9 px-0"
      variant="outline"
      aria-label="Check the steps again"
      title="Check the steps again"
      disabled
    >
      <RefreshCw size={15} />
    </Button>
  {/snippet}
  <ol class="divide-y divide-border">
    {#each steps as step (step.id)}
      <li class="flex gap-3 py-3 first:pt-0 last:pb-0">
        <StatusDot tone={STEP_TONE[step.state]} size="md" class="mt-1.5" label={step.state.replace('_', ' ')} />
        <div class="min-w-0 flex-1">
          <div class="flex flex-wrap items-baseline gap-x-2">
            <span class="font-medium" class:text-muted-foreground={step.state === 'skipped' || step.state === 'not_run'}
              >{step.number}. {step.title}</span
            >
            <span class="text-sm" class:text-destructive={step.state === 'failed'}
              class:text-muted-foreground={step.state !== 'failed'}>{step.detail}</span
            >
          </div>
          {#if step.state === 'failed' && step.fix}
            <p class="mt-1 text-sm">
              <span class="font-medium">What to do:</span>
              {step.fix} Then check again.
            </p>
          {/if}
        </div>
      </li>
    {/each}
  </ol>
</Panel>
