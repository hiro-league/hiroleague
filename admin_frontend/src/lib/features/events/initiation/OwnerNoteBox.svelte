<script lang="ts">
  // mockup
  // The owner's note on a wake or a run of memory extraction: right or wrong, and a few words. Kept with it; nothing
  // reads the notes yet.
  //
  // Built from: the UI kit's SectionLabel, Segmented and Feedback; shadcn-svelte's Textarea and Button.
  import { Button } from '$kit/components/ui/button/index.js';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import Feedback from '$kit/ui/feedback.svelte';
  import { Action } from '$kit/state/action.svelte';
  import type { OwnerNote } from './initiation-mock';

  let { note, onsave }: { note: OwnerNote; onsave: (n: OwnerNote) => void } = $props();

  // svelte-ignore state_referenced_locally: the panel is rebuilt per wake ({#key}), so the note is read once
  let verdict = $state(note.verdict);
  // svelte-ignore state_referenced_locally
  let words = $state(note.words);
  const changed = $derived(verdict !== note.verdict || words !== note.words);
  const saving = new Action();
  const VERDICTS = [
    { value: 'right' as const, label: 'Right' },
    { value: 'wrong' as const, label: 'Wrong' }
  ];
</script>

<div class="grid gap-3">
  <SectionLabel level={3}>Note</SectionLabel>
  <Segmented label="Right or wrong" size="sm" options={VERDICTS} value={verdict} onchange={(v) => (verdict = v)} class="w-fit" />
  <Textarea rows={2} aria-label="Note" bind:value={words} />
  <div class="flex items-center gap-3">
    <Button
      size="sm"
      disabled={!changed || verdict === null}
      onclick={() =>
        void saving.run(() => {
          onsave({ verdict, words });
          return Promise.resolve('Saved.');
        })}>Save</Button
    >
    <Feedback action={saving} />
  </div>
</div>
