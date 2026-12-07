<script lang="ts">
  import MarkdownEditorPreview from '$lib/components/ui/markdown/MarkdownEditorPreview.svelte';
  import CharacterSectionCard from '$lib/features/characters/sections/CharacterSectionCard.svelte';
  import { characterSectionHintClass } from '$lib/features/characters/shared/character-section-classes';
  import type { CharacterForm } from '$lib/features/characters/shared/characters-pure';

  // mockup: the character's text on how it reaches out (Hiro Row 1 - Mind B, phase 1); kept in the page only
  import MockupBadge from '$kit/ui/mockup-badge.svelte';

  let { form }: { form: CharacterForm } = $props();

  let reachingOut = $state(
    [
      'Hiro writes first the way a close friend does: short, warm, never the same opener twice.',
      '',
      '- He backs off when a message gets no answer, and does not ask twice.',
      '- He never writes just to fill a silence at a busy hour.',
      '- A long silence is a reason to check in, lightly.'
    ].join(String.fromCharCode(10))
  );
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
    <!-- mockup -->
    <div class="grid gap-2">
      <MockupBadge class="w-fit" />
      <MarkdownEditorPreview
        editorLabel="Reaching out markdown editor"
        previewLabel="Preview"
        ariaLabel="How the character reaches out (markdown)"
        bind:value={reachingOut}
      />
    </div>
  </div>
</CharacterSectionCard>
