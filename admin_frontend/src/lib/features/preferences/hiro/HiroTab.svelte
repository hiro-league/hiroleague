<script lang="ts">
  /** Settings, Hiro: who Hiro is, what it chats with, its voice and its face. Two rights: its character's parts show
   *  with `assistant.characters`; the model, voice and face (preferences) with `settings`. */
  import { can } from '$kit/state/pages';
  import { who } from '$kit/state/who.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import CheckboxField from '$kit/ui/checkbox-field.svelte';
  import Field from '$kit/ui/field.svelte';
  import Loading from '$kit/ui/loading.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import Section from '$kit/ui/section.svelte';
  import MarkdownEditorPreview from '$lib/components/ui/markdown/MarkdownEditorPreview.svelte';
  import CharacterPhotoCropModal from '$lib/features/characters/modals/CharacterPhotoCropModal.svelte';
  import CharacterPhoto from '$lib/features/characters/sections/CharacterPhoto.svelte';
  import { PREFERENCES_SECTION_BODY_IDS as IDS } from '$lib/features/preferences/shared/preferences-section-a11y';
  import { PREFERENCE_TAB_IDS, PREFERENCE_TAB_PANEL_IDS } from '$lib/features/preferences/shared/preferences-tabs';
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import PrefManifestCard from '$lib/features/preferences/widgets/manifest/PrefManifestCard.svelte';
  import type { HiroEditor } from './hiro-editor.svelte';
  import { HIRO_MANIFEST } from './hiro-manifest';

  let { hiro, ctrl }: { hiro: HiroEditor; ctrl: PreferencesController } = $props();
  const uid = $props.id();

  const now = $derived(hiro.now.data);
  const form = $derived(hiro.form.value);
  // Someone who may only see Hiro reads the same page, with nothing to change
  const canEdit = $derived(can(who.me, 'assistant.characters', 'use'));
  const locked = $derived(!canEdit || hiro.busy);
  const ownProfiles = $derived(!!form && form.ai_profiles.length + form.voice_profiles.length > 0);
</script>

{#snippet settingsCard(id: string)}
  {#each ctrl.draft ? HIRO_MANIFEST.cards.filter((c) => c.id === id) : [] as card (card.id)}
    <PrefManifestCard {ctrl} {card} />
  {/each}
{/snippet}

<div id={PREFERENCE_TAB_PANEL_IDS.hiro} role="tabpanel" aria-labelledby={PREFERENCE_TAB_IDS.hiro} class="grid min-w-0 grid-cols-1 gap-4">
  {#if hiro.now.error}
    <Notice message={hiro.now.error} />
  {/if}
  {#if ctrl.error}
    <Notice message={ctrl.error} />
  {/if}
  {#if now && form}
    {#if ownProfiles}
      <Notice tone="warning" title="Hiro has profiles of its own, used before the ones picked under Model and voice">
        {#if now.aiProfiles}<p>AI profiles: {now.aiProfiles}</p>{/if}
        {#if now.voiceProfiles}<p>Voice profiles: {now.voiceProfiles}</p>{/if}
        {#snippet actions()}
          <Button variant="outline" size="sm" disabled={locked} onclick={hiro.dropOwnProfiles}>Remove them</Button>
        {/snippet}
      </Notice>
    {/if}
    <Section title="Profile" collapsible indentBody bodyId={IDS.hiroProfile}>
      <!-- Locked inside each section, so a section still folds for someone who may only see Hiro -->
      <fieldset disabled={locked} class="grid min-w-0 gap-6 lg:grid-cols-[160px_minmax(0,1fr)] lg:items-start">
        <div class="grid justify-items-start gap-3">
          <CharacterPhoto photo={now.character.photo_data_url} onPick={(e) => void hiro.photo.pickPhoto(e)} />
        </div>
        <div class="grid min-w-0 gap-4">
          <Field label="Name" for="{uid}-name" class="w-full md:max-w-xs" error={hiro.nameMissing ? 'Hiro needs a name.' : undefined}>
            <Input id="{uid}-name" bind:value={form.name} />
          </Field>
          <Field label="Description" for="{uid}-description">
            <Textarea id="{uid}-description" class="min-h-24" bind:value={form.description} />
          </Field>
          <CheckboxField label="Emotions enabled" bind:checked={form.emotions_enabled} disabled={locked} />
        </div>
      </fieldset>
    </Section>
  {:else if hiro.now.loading}
    <Loading label="Loading Hiro…" />
  {/if}
  {@render settingsCard('hiroModels')}
  {#if now && form}
    <Section title="Instructions" collapsible indentBody bodyId={IDS.hiroInstructions}>
      <fieldset disabled={locked} class="min-w-0">
        <MarkdownEditorPreview editorLabel="Text" previewLabel="Preview" ariaLabel="Instructions (markdown)" bind:value={form.prompt} />
      </fieldset>
    </Section>
    <Section title="Backstory" collapsible indentBody bodyId={IDS.hiroBackstory}>
      <fieldset disabled={locked} class="min-w-0">
        <MarkdownEditorPreview editorLabel="Text" previewLabel="Preview" ariaLabel="Backstory (markdown)" bind:value={form.backstory} />
      </fieldset>
    </Section>
    <!-- How Hiro starts a conversation by itself (Hiro Row 1 - Mind B): only the initiation turn is given it -->
    <Section title="Reaching out" collapsible indentBody bodyId={IDS.hiroReachingOut}>
      <fieldset disabled={locked} class="min-w-0">
        <MarkdownEditorPreview editorLabel="Text" previewLabel="Preview" ariaLabel="Reaching out (markdown)" bind:value={form.reaching_out} />
      </fieldset>
    </Section>
  {/if}
  {@render settingsCard('face')}
</div>

<CharacterPhotoCropModal
  open={hiro.photo.cropOpen}
  busy={hiro.busy}
  cropZoom={hiro.photo.cropZoom}
  cropX={hiro.photo.cropX}
  cropY={hiro.photo.cropY}
  onDismiss={hiro.photo.dismissCropModal}
  onCropZoomChange={hiro.photo.handleCropZoom}
  onCropXChange={hiro.photo.handleCropPanX}
  onCropYChange={hiro.photo.handleCropPanY}
  onCropCanvasChange={hiro.photo.handleCropCanvas}
  onSubmitPhoto={() => void hiro.photo.submitPhoto()}
/>
