<script lang="ts">
  // mockup
  // Settings > Agent > Initiation (Hiro Row 1 - Mind B, phase 1): the initiation turn's AI profile and its prompt,
  // beside Hiro's other jobs. Nothing is saved.
  //
  // Built from: the UI kit's MockupBadge; this folder's JobPromptMock.
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import JobPromptMock from './JobPromptMock.svelte';
  import { INITIATION_PROMPT } from './job-prompts-mock';

  let { ctrl }: { ctrl: PreferencesController } = $props();
</script>

<div class="grid gap-3">
  <MockupBadge class="w-fit" />
  <JobPromptMock
    {ctrl}
    job="Initiation turn"
    prompt={INITIATION_PROMPT}
    hint="Sent when Hiro wakes for a person: how it decides whether to start a conversation, and what it writes. Authored in Markdown."
  />
</div>
