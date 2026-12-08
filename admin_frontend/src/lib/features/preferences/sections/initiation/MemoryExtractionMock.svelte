<script lang="ts">
  // mockup
  // Settings > Agent > Agent memory (Hiro Row 1 - Mind B, phase 1): how many turns pass between two runs of memory
  // extraction, beside "Turns per memory batch", the size a person's short-term memory is held to, and memory
  // extraction's AI profile and prompt. The values stay in the page; nothing is saved.
  //
  // Built from: the UI kit's Field and MockupBadge; shadcn-svelte's Input; this folder's JobPromptMock.
  import { Input } from '$kit/components/ui/input/index.js';
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import Field from '$kit/ui/field.svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import JobPromptMock from './JobPromptMock.svelte';
  import { EXTRACTION_PROMPT } from './job-prompts-mock';

  let { ctrl }: { ctrl: PreferencesController } = $props();

  const uid = $props.id();
  let turns = $state(3);
  let size = $state(40);
</script>

<div class="grid gap-3 font-sans">
  <MockupBadge class="w-fit" />
  <div class="grid gap-3 sm:grid-cols-2">
    <Field
      label="Turns per memory extraction"
      for="{uid}-turns"
      help="How many turns pass before memory extraction reads them and updates About you and short-term memory."
    >
      <Input id="{uid}-turns" type="number" min={1} max={20} step={1} bind:value={turns} />
    </Field>
    <Field
      label="Short-term memory size"
      for="{uid}-size"
      help="The most items kept in a person's short-term memory. Past it, the items longest not spoken of leave first, the lightest before the others."
    >
      <Input id="{uid}-size" type="number" min={5} max={200} step={1} bind:value={size} />
    </Field>
  </div>
  <JobPromptMock
    {ctrl}
    job="Memory extraction"
    prompt={EXTRACTION_PROMPT}
    hint="Sent with the new exchanges: how memory extraction updates About you and short-term memory, and closes a question asked. Authored in Markdown."
  />
</div>
