<script lang="ts">
  // mockup
  // One of Hiro's jobs as Settings > Agent shows it (Hiro Row 1 - Mind B, phase 1): the AI profile the job uses,
  // picked from the workspace's profiles, and its prompt, edited in the page's prompt editor. Drawn as the reminder
  // agent's two fields are (PrefProfileField, PromptField). The values stay in the page; nothing is saved.
  //
  // Built from: the UI kit's Field, PickSelect and HelpTip; shadcn-svelte's Button; the admin's PromptEditorDialog.
  import { Button } from '$kit/components/ui/button/index.js';
  import Field from '$kit/ui/field.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import HelpTip from '$kit/ui/help-tip.svelte';
  import { cn } from '$lib/utils';
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import PromptEditorDialog from '$lib/features/preferences/widgets/prompts/PromptEditorDialog.svelte';
  import type { PromptSavePayload } from '$lib/features/preferences/widgets/prompts/prompt-editor';

  interface Props {
    ctrl: PreferencesController;
    /** The job's name, as its fields' labels say it: "Initiation turn". */
    job: string;
    /** The prompt's first draft. */
    prompt: string;
    /** What the prompt is for, on hover. */
    hint: string;
  }
  let { ctrl, job, prompt, hint }: Props = $props();

  const uid = $props.id();
  let profile = $state('');
  // svelte-ignore state_referenced_locally: the draft is the field's own first value
  let text = $state(prompt);
  let open = $state(false);

  const profiles = $derived(
    Object.entries(ctrl.draft?.ai?.profiles ?? {})
      .map(([id, p]) => ({ value: id, label: p.label }))
      .sort((a, b) => a.label.localeCompare(b.label))
  );
  const isDefault = $derived(text === prompt);

  function onSave(payload: PromptSavePayload): Promise<boolean> {
    if (payload.kind === 'single') text = payload.value;
    return Promise.resolve(true);
  }
</script>

<div class="grid gap-3 font-sans sm:grid-cols-2">
  <Field label="{job} AI profile" for="{uid}-profile">
    <PickSelect
      id="{uid}-profile"
      class="h-8 w-full text-sm"
      label="{job} AI profile"
      value={profile}
      options={[{ value: '', label: 'Not set' }, ...profiles]}
      onchange={(v) => (profile = v)}
    />
  </Field>
</div>
<div class="flex flex-wrap items-center justify-between gap-3">
  <div class="flex items-center gap-2">
    <span class="inline-flex items-center gap-1.5 font-sans text-[0.9375rem] font-semibold text-foreground">
      {job} prompt
      <HelpTip text={hint} label="{job} prompt" />
    </span>
    <span class={cn('rounded-full border px-2 py-0.5 text-xs font-medium', isDefault ? 'border-border/60 text-muted-foreground' : 'border-primary/40 text-primary')}>
      {isDefault ? 'Default' : 'Customized'}
    </span>
  </div>
  <Button variant="outline" size="sm" onclick={() => (open = true)}>Edit prompt</Button>
</div>

<PromptEditorDialog
  {open}
  title="Edit: {job} prompt"
  ariaLabel="{job} prompt (markdown)"
  editorLabel="{job} prompt editor"
  model={{ kind: 'single', initialValue: text, defaultText: prompt }}
  {onSave}
  onClose={() => (open = false)}
/>
