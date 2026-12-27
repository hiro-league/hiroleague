<script lang="ts">
  // Adds a voice for the speech server in the home to copy: a clip of someone speaking, and the words it says.
  import { Plus, Upload, X } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import { Action } from '$kit/state/action.svelte';
  import Feedback from '$kit/ui/feedback.svelte';
  import Field from '$kit/ui/field.svelte';
  import FileButton from '$kit/ui/file-button.svelte';
  import { addVoiceClip } from '$lib/api/voice';

  let { onadded }: { onadded: (v: { id: string; label: string }) => unknown } = $props();
  const uid = $props.id();

  let open = $state(false);
  let name = $state('');
  let words = $state('');
  let clip = $state<File | null>(null);
  const adding = new Action();

  const add = () =>
    adding.run(async () => {
      if (!clip) return;
      const label = name.trim();
      const { voice_id } = await addVoiceClip({ name: label, words: words.trim(), clip });
      open = false;
      name = words = '';
      clip = null;
      await onadded({ id: voice_id, label });
    });
</script>

{#if open}
  <div class="grid gap-3 rounded-md bg-muted/50 p-3">
    <div class="flex items-center justify-between">
      <span class="font-sans text-sm font-semibold">Add a voice</span>
      <Button size="sm" variant="ghost" onclick={() => (open = false)} aria-label="Close"><X size={14} /></Button>
    </div>
    <div class="flex flex-wrap items-center gap-2">
      <FileButton accept="audio/*" onfiles={(files) => (clip = files[0])}><Upload size={13} /> Choose a clip</FileButton>
      <span class="text-xs text-muted-foreground">{clip ? clip.name : 'One person speaking, 3 to 30 seconds'}</span>
    </div>
    <Field label="Name" for="{uid}-name"><Input id="{uid}-name" bind:value={name} maxlength={80} placeholder="e.g. Warm man" /></Field>
    <Field label="Words in the clip" for="{uid}-words" hint="Optional. Exactly as they are said, for a closer copy.">
      <Textarea id="{uid}-words" rows={2} bind:value={words} maxlength={1000} dir="auto" />
    </Field>
    <div class="flex items-center gap-3">
      <Button size="sm" onclick={add} disabled={!clip || !name.trim() || adding.busy}>{adding.busy ? 'Adding…' : 'Add'}</Button>
      <Feedback action={adding} />
    </div>
  </div>
{:else}
  <div><Button size="sm" variant="outline" onclick={() => (open = true)}><Plus size={13} /> Add a voice</Button></div>
{/if}
