<script lang="ts">
  /**
   * Voice profile editor (Phase 7b): everything HomeHiro's TTS editor had, shaped like the core's AI
   * profile editor — Name; a Model group with the admin's shared provider → model picker (the catalog's
   * speech models); the Voice, by the model's provider (Gemini's studio voices, voice library and our own voices; or the
   * person's ElevenLabs voices; or the clips a server in the home copies), each with a sample; the speaking style; the
   * prompt it goes in; the profile that speaks when it can't; and Try it on the right. A profile whose voice its provider
   * no longer has says so. Designing a Gemini voice happens inside the Voice section (My voices), as in HomeHiro. Saved through the preferences API (`voice.profiles`).
   */
  import { untrack } from 'svelte';
  import type { CatalogProviderRow } from '$lib/api/catalog';
  import { Action } from '$kit/state/action.svelte';
  import { Draft } from '$kit/state/draft.svelte';
  import { Copy, Trash2, TriangleAlert } from '@lucide/svelte';
  import Section from '$kit/ui/section.svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import * as Dialog from '$kit/components/ui/dialog/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import Field from '$kit/ui/field.svelte';
  import DailyLimitField from '$lib/catalog/DailyLimitField.svelte';
  import { DAILY_LIMIT_DEFAULT, dailyLimitProblem } from '$lib/catalog/daily-limit';
  import SingleModelPicker from '$lib/features/preferences/SingleModelPicker.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import type { VoiceProfileFields, VoiceProfileRow } from '$lib/api/voice';
  import AccountVoicePicker from './AccountVoicePicker.svelte';
  import GeminiVoicePicker from './GeminiVoicePicker.svelte';
  import VoiceTryIt from './VoiceTryIt.svelte';
  import { fieldsOf, type VoiceController } from './voice-controller.svelte';
  import { onModel, partOf, providerOf, standInOf, type ProviderPart } from './voice-rules';

  let {
    open = $bindable(false),
    profile,
    copyOf = null,
    ctrl,
    catalogProviders,
    activeProviderIds,
    onsaved
  }: {
    open?: boolean;
    profile: VoiceProfileRow | null;
    /** A new profile starting as a copy of this one (Duplicate). */
    copyOf?: VoiceProfileRow | null;
    ctrl: VoiceController;
    catalogProviders: CatalogProviderRow[];
    activeProviderIds: Set<string>;
    onsaved?: (id: string) => void;
  } = $props();

  const uid = $props.id();

  const NEW: VoiceProfileFields = {
    label: 'New voice profile',
    model: 'google:gemini-3.8-flash-tts',
    voice: 'kore',
    voice_label: 'Kore',
    style: '',
    prompt: '',
    fallback: null,
    max_cost_day: DAILY_LIMIT_DEFAULT
  };
  // The profile being edited. UI kit step 5, rule 1 (every editor with Save asks before its changes are lost):
  // leaving the page while the dialog is open with edits asks first; a closed dialog never does.
  const form = new Draft<VoiceProfileFields>(
    { ...NEW },
    {
      guard: () => open,
      save: async (fields) => {
        const id = await ctrl.save(editingId, fields);
        open = false;
        onsaved?.(id);
      }
    }
  );
  const d = $derived(form.value);
  // Counts the times the dialog opened: the voice picker starts afresh each time.
  let opened = $state(0);
  // The saved profile being edited; null for a new one (or after Duplicate, which saves a new profile).
  let editingId = $state<string | null>(null);
  const removing = new Action();
  let confirmDelete = $state(false);
  const provider = $derived(providerOf(d.model));
  const providerName = $derived(ctrl.providerName(provider));
  const ownPrompt = $derived(ctrl.catalog?.providers[provider]?.prompt);
  const fallbackOptions = $derived(ctrl.profiles.filter((p) => p.id !== editingId));
  // The voice and prompt this profile had on the providers it was moved off while the dialog is open
  let left: Record<string, ProviderPart> = {};

  function pickModel(id: string) {
    left[provider] = partOf(d);
    form.value = onModel($state.snapshot(d), id, {
      catalog: ctrl.catalog,
      standIn: standInOf(ctrl.profiles, ctrl.hiroProfile, editingId),
      before: left[providerOf(id)]
    });
  }

  // Said under a field only where a provider reads it its own way
  const STYLE: Record<string, { hint: string; placeholder: string }> = {
    google: {
      hint: 'Tone, pace, accent and emotion, in plain words. It is never read aloud.',
      placeholder: 'e.g. Warm and calm, medium pace, a slight smile in the voice.'
    },
    elevenlabs: { hint: 'A few words, for replies with no feeling of their own.', placeholder: 'e.g. bright, sunny, inviting' },
    audio_cpp: { hint: 'The language and accent, in a few English words.', placeholder: 'e.g. Egyptian Arabic, everyday Cairo dialect' }
  };
  const PROMPT: Record<string, string> = {
    google: '{feeling} and {action} come from the reply. A feeling takes the place of {style}.',
    elevenlabs: '{feeling} and {action} come from the reply. A feeling takes the place of {style}. Add a [tag] of your own to use it in every reply.'
  };
  const style = $derived(STYLE[provider] ?? STYLE.google);

  const saving = $derived(form.action.busy || removing.busy);
  const error = $derived(form.action.error || removing.error || null);

  // A fresh draft each time the dialog opens.
  $effect(() => {
    if (!open) return;
    const next: VoiceProfileFields = profile
      ? fieldsOf(profile)
      : copyOf
        ? { ...fieldsOf(copyOf), label: `${copyOf.label} (copy)` }
        : { ...NEW, prompt: untrack(() => ctrl.catalog?.providers.google?.prompt ?? '') };
    // Built from `next`, not by reading the draft back: reading it here made the effect re-run on every edit.
    untrack(() => {
      form.load(next, true);
      opened += 1;
      editingId = profile?.id ?? null;
      form.action.clear();
      removing.clear();
      confirmDelete = false;
      left = {};
    });
  });
  const dirty = $derived(form.dirty);
  const current = $derived(ctrl.profiles.find((p) => p.id === editingId) ?? null);
  // The saved voice is gone at Google (designed voices expire after a year) and wasn't changed yet.
  const voiceGone = $derived(current?.voice_ok === false && d.voice === current.voice);
  // Hiro's own voice (`voice.hiro_profile`) counts as a use too, as in the list; without it the editor said
  // "Nothing uses this profile yet" for Hiro's voice.
  const standsIn = $derived(current ? ctrl.standsInFor(current.id) : []);
  const usedBy = $derived(
    current ? [...(ctrl.hiroProfile === current.id ? ["Hiro's voice"] : []), ...current.used_by.map(ctrl.useLabel)] : []
  );

  function useVoice(v: { id: string; label: string }) {
    d.voice = v.id;
    d.voice_label = v.label;
  }

  async function remove() {
    if (!current) return;
    const id = current.id;
    await removing.run(() => ctrl.remove(id));
    if (!removing.error) open = false;
  }
</script>

<Dialog.Root bind:open>
  <Dialog.Content class="max-h-[calc(100vh-2rem)] overflow-y-auto sm:max-w-6xl">
    <Dialog.Header>
      <Dialog.Title class="flex items-center gap-2">
        {current ? `Edit ${d.label || 'Untitled'}` : 'New voice profile'}
        {#if !current}<Badge variant="outline">New</Badge>{:else if dirty}<Badge variant="outline">Unsaved</Badge>{/if}
      </Dialog.Title>
      <Dialog.Description>
        {usedBy.length || standsIn.length ? `Used by ${[...usedBy, ...standsIn].join(', ')}.` : 'Nothing uses this profile yet.'}
      </Dialog.Description>
    </Dialog.Header>

    <div class="grid gap-4 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
      <div class="grid content-start gap-4">
        <Field label="Name" for="{uid}-name"><Input id="{uid}-name" bind:value={d.label} maxlength={80} placeholder="e.g. Door alert" /></Field>

        <Section title="Model">
          <SingleModelPicker
            embedded
            label="Speech model"
            hint="The model that speaks."
            selectedId={d.model}
            catalogModels={ctrl.speechModels}
            catalogLoaded={ctrl.speechModelsLoaded}
            catalogAllProviders={catalogProviders}
            workspaceActiveProvidersResolved
            workspaceActiveProviderIds={activeProviderIds}
            busy={false}
            emptyProviders="No speech models in the catalog."
            emptyModelsForProvider="This provider lists no speech models."
            emptyText="No model picked yet."
            clearTitle="Clear the model"
            onSelect={(id) => {
              if (id) pickModel(id);
            }}
          />
        </Section>

        <Section title="Voice">
          <div class="flex items-baseline justify-end">
            <span class="text-xs text-muted-foreground">Using <span class="font-medium text-foreground">{d.voice_label || d.voice || 'no voice yet'}</span></span>
          </div>
          {#if voiceGone}
            <p class="flex items-center gap-1.5 text-sm text-destructive">
              <TriangleAlert size={15} /> {providerName} no longer has this voice. Pick another.
            </p>
          {/if}
          {#key `${opened} ${provider}`}
            {#if provider === 'google'}
              <GeminiVoicePicker value={d.voice} designLanguages={ctrl.catalog?.design_languages ?? []} onpick={useVoice} />
            {:else}
              <AccountVoicePicker {provider} {providerName} value={d.voice} onpick={useVoice} />
            {/if}
          {/key}
        </Section>

        <Field label="Speaking style" for="{uid}-style" hint={style.hint}>
          <Textarea id="{uid}-style" rows={3} bind:value={d.style} maxlength={2000} placeholder={style.placeholder} />
        </Field>

        <Field
          label="Prompt"
          for="{uid}-prompt"
          hint={PROMPT[provider]}
          onreset={ownPrompt !== undefined && d.prompt !== ownPrompt ? () => (d.prompt = ownPrompt ?? d.prompt) : undefined}
        >
          <Textarea id="{uid}-prompt" rows={provider === 'google' ? 14 : 4} bind:value={d.prompt} maxlength={4000} class="font-mono text-xs" />
        </Field>

        <Field label="When it can't speak, use" for="{uid}-fallback">
          <PickSelect
            id="{uid}-fallback"
            value={d.fallback ?? ''}
            options={[{ value: '', label: 'Nobody: nothing is said' }, ...fallbackOptions.map((p) => ({ value: p.id, label: p.label }))]}
            onchange={(v) => (d.fallback = v || null)}
            label="When it can't speak, use"
            class="h-8 w-full text-sm"
          />
        </Field>

        <DailyLimitField
          id="{uid}-cost"
          bind:value={d.max_cost_day}
          hint={d.fallback ? 'Past it, the other profile speaks until midnight.' : "Past it, this profile's clips are refused until midnight."}
        />
      </div>

      <div class="grid content-start self-start lg:sticky lg:top-0">
        <VoiceTryIt editing={{ id: editingId, fields: d, dirty }} profiles={ctrl.profiles} catalog={ctrl.catalog} people={ctrl.people} />
      </div>
    </div>

    {#if error}<Notice message={error} />{/if}
    {#if confirmDelete && current}
      <div class="flex flex-wrap items-center gap-2 rounded-md border border-destructive/40 px-3 py-2 text-sm">
        <span class="flex-1">
          Delete "{current.label}"?{usedBy.length ? ` ${usedBy.join(', ')} will have no voice until another is picked.` : ''}
        </span>
        <Button size="sm" variant="destructive" disabled={saving} onclick={remove}>Delete</Button>
        <Button size="sm" variant="ghost" onclick={() => (confirmDelete = false)}>Cancel</Button>
      </div>
    {/if}

    <Dialog.Footer class="sm:justify-between">
      <Button variant="destructive" disabled={!current || saving} onclick={() => (confirmDelete = true)}><Trash2 size={13} /> Delete</Button>
      <span class="flex gap-2">
        <Button
          variant="outline"
          disabled={!current}
          onclick={() => {
            // Duplicate: the same settings as a new profile (saved under a new name).
            form.value.label = `${d.label} (copy)`;
            editingId = null;
          }}><Copy size={13} /> Duplicate</Button
        >
        <Button variant="outline" onclick={() => (open = false)}>Cancel</Button>
        <Button onclick={form.save} disabled={saving || !d.label.trim() || !d.voice.trim() || !!dailyLimitProblem(d.max_cost_day) || (!!current && !dirty)}>Save</Button>
      </span>
    </Dialog.Footer>
  </Dialog.Content>
</Dialog.Root>
