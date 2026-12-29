<script lang="ts">
  import { ImageIcon } from '@lucide/svelte';
  import { Checkbox } from '$kit/components/ui/checkbox/index.js';
  import Field from '$kit/ui/field.svelte';
  import { Input } from '$kit/components/ui/input/index.js';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import CharacterPhoto from '$lib/features/characters/sections/CharacterPhoto.svelte';
  import CharacterSectionCard from '$lib/features/characters/sections/CharacterSectionCard.svelte';
  import type { CharacterDetail } from '$lib/api/characters';
  import type { CharacterForm } from '$lib/features/characters/shared/characters-pure';

  let {
    form,
    characterId,
    selected,
    onPickPhoto
  }: {
    form: CharacterForm;
    characterId: string | null | undefined;
    selected: CharacterDetail | null;
    onPickPhoto: (event: Event) => void;
  } = $props();
  const uid = $props.id();
</script>

<CharacterSectionCard title="Profile">
  {#if !characterId}
    <Field label="Character id" for="{uid}-id" class="mb-4 max-w-md">
      <Input id="{uid}-id" bind:value={form.new_id} />
    </Field>
  {/if}

  <div class="grid gap-6 lg:grid-cols-[160px_minmax(0,1fr)] lg:items-start">
    <div class="grid justify-items-start gap-3">
      {#if characterId}
        <CharacterPhoto photo={selected?.photo_data_url} onPick={onPickPhoto} />
      {:else}
        <div
          class="grid size-36 place-items-center rounded-md border border-dashed bg-muted text-muted-foreground sm:size-40"
        >
          <ImageIcon size={40} />
        </div>
        <p class="max-w-[11rem] text-xs text-muted-foreground">
          Save the character first, then you can upload a photo.
        </p>
      {/if}
    </div>

    <div class="grid min-w-0 gap-4">
      <Field label="Display name" for="{uid}-name" class="w-full md:max-w-[33%] md:min-w-[12rem]">
        <Input id="{uid}-name" bind:value={form.name} />
      </Field>

      <Field label="Description" for="{uid}-description">
        <Textarea id="{uid}-description" class="min-h-24" bind:value={form.description} />
      </Field>

      <label class="flex cursor-pointer items-center gap-2 font-sans text-sm font-semibold text-foreground">
        <Checkbox bind:checked={form.emotions_enabled} />
        Emotions enabled
      </label>
    </div>
  </div>
</CharacterSectionCard>
