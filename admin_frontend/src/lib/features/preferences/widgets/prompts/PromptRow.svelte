<script lang="ts">
  /**
   * One text of Hiro's in Settings: its name, a badge or a control beside it, and the button that opens it in the prompt
   * editor. Prompts, Hiro's own texts and its skills are all drawn by it, so they look and open the same way; it takes
   * the one grid column it is placed in.
   */
  import type { Snippet } from 'svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import HelpTip from '$kit/ui/help-tip.svelte';
  import PromptEditorDialog from './PromptEditorDialog.svelte';
  import type { PromptDialogModel, PromptSavePayload } from './prompt-editor';

  type Props = {
    label: string;
    /** Shown on hover over the name (a preference's path). */
    path?: string;
    help?: string;
    /** Beside the name: "Default" / "Customized". */
    badge?: Snippet;
    /** In the name's place: a skill's switch, which holds its name. */
    lead?: Snippet;
    model: PromptDialogModel;
    /** The dialog's title; "Edit: <label>" without one. */
    title?: string;
    /** A line under the dialog's title (when a skill applies). */
    description?: string;
    ariaLabel: string;
    editorLabel?: string;
    /** Only to read: the button says Read, and the editor changes nothing. */
    readOnly?: boolean;
    onSave?: (payload: PromptSavePayload) => Promise<boolean>;
    pending?: boolean;
  };

  let {
    label,
    path,
    help,
    badge,
    lead,
    model,
    title,
    description,
    ariaLabel,
    editorLabel,
    readOnly = false,
    onSave,
    pending = false
  }: Props = $props();

  let open = $state(false);
</script>

<div data-field-anchor={path} class="flex items-center justify-between gap-3">
  {#if lead}
    {@render lead()}
  {:else}
    <div class="flex min-w-0 flex-wrap items-center gap-2">
      <span class="inline-flex items-center gap-1.5 font-sans text-[0.9375rem] font-semibold text-foreground">
        <span class="pref-field-label" title={path}>{label}</span>
        {#if help?.trim()}
          <HelpTip text={help} {label} />
        {/if}
      </span>
      {@render badge?.()}
    </div>
  {/if}
  <Button
    variant="outline"
    size="sm"
    class="shrink-0"
    aria-label={readOnly ? `Read ${label}` : undefined}
    onclick={() => (open = true)}
  >
    {readOnly ? 'Read' : 'Edit prompt'}
  </Button>
</div>

<PromptEditorDialog
  {open}
  title={title ?? (readOnly ? label : `Edit: ${label}`)}
  {description}
  {ariaLabel}
  {editorLabel}
  {model}
  {readOnly}
  {onSave}
  onClose={() => (open = false)}
  {pending}
/>
