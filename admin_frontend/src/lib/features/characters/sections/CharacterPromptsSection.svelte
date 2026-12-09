<script lang="ts">
  import MarkdownEditorPreview from '$lib/components/ui/markdown/MarkdownEditorPreview.svelte';
  import CharacterSectionCard from '$lib/features/characters/sections/CharacterSectionCard.svelte';
  import { characterSectionHintClass } from '$lib/features/characters/shared/character-section-classes';
  import type { CharacterForm } from '$lib/features/characters/shared/characters-pure';

  let { form }: { form: CharacterForm } = $props();
</script>

<CharacterSectionCard title="Character prompts">
  {#snippet hint()}
    <p class={characterSectionHintClass}>
      Markdown hints:
      <code class="rounded bg-muted px-1 py-0.5 font-mono text-xs">**bold**</code>,
      <code class="rounded bg-muted px-1 py-0.5 font-mono text-xs">*italic*</code>,
      <code class="rounded bg-muted px-1 py-0.5 font-mono text-xs">`code`</code>, headings (
      <code class="rounded bg-muted px-1 py-0.5 font-mono text-xs">#</code>), blank-line paragraphs, and lists when
      every line starts with
      <code class="rounded bg-muted px-1 py-0.5 font-mono text-xs">- </code>.
    </p>
  {/snippet}

  <div class="grid gap-8">
    <MarkdownEditorPreview
      editorLabel="Prompt markdown editor"
      previewLabel="Preview"
      ariaLabel="Character prompt (markdown)"
      bind:value={form.prompt}
    />
    <MarkdownEditorPreview
      editorLabel="Backstory markdown editor"
      previewLabel="Preview"
      ariaLabel="Character backstory (markdown)"
      bind:value={form.backstory}
    />
    <!-- How the character starts a conversation by itself (Hiro Row 1 - Mind B): only the initiation turn is given it -->
    <MarkdownEditorPreview
      editorLabel="Reaching out markdown editor"
      previewLabel="Preview"
      ariaLabel="How the character reaches out (markdown)"
      bind:value={form.reaching_out}
    />
  </div>
</CharacterSectionCard>
