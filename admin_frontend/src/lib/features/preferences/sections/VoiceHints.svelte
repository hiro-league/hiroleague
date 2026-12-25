<script lang="ts">
  /**
   * Settings → General → Voice messages: the voice hints (`llm.voice_hints`): the languages, the names Hiro knows, the
   * person's own words, free text. Each edit goes to the page's draft, saved with the page's Save. "What is sent" is the
   * core's own answer for the picked voice message model, from the draft: the same function builds the request.
   *
   * Built from: the UI kit's Section, Field, PickSelect and SectionLabel; shadcn-svelte's Badge, Input, Textarea, Toggle.
   */
  import { X } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import { Toggle } from '$kit/components/ui/toggle/index.js';
  import { Resource } from '$kit/state/resource.svelte';
  import Field from '$kit/ui/field.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import Section from '$kit/ui/section.svelte';
  import { getVoiceHintChoices, getVoiceHintsSent } from '$lib/api/preferences';
  import { usePrefField } from '$lib/features/preferences/shared/preferences-field.svelte';
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { addHintWord, sameHintWord } from './voice-hints';

  let { ctrl }: { ctrl: PreferencesController } = $props();
  const uid = $props.id();

  const picked = usePrefField<string | null>(() => ctrl, () => 'llm.default_stt');
  const languages = usePrefField<string[]>(() => ctrl, () => 'llm.voice_hints.languages');
  const namesOff = usePrefField<string[]>(() => ctrl, () => 'llm.voice_hints.names_off');
  const words = usePrefField<string[]>(() => ctrl, () => 'llm.voice_hints.words');
  const freeText = usePrefField<string>(() => ctrl, () => 'llm.voice_hints.free_text');

  const choices = new Resource((signal) => getVoiceHintChoices(signal));
  const languageOptions = $derived((choices.data?.languages ?? []).map((l) => ({ value: l.code, label: l.name })));
  const languageName = (code: string) => languageOptions.find((l) => l.value === code)?.label ?? code;

  const draft = $derived({
    model: picked.value || null,
    languages: [...(languages.value ?? [])],
    names_off: [...(namesOff.value ?? [])],
    words: [...(words.value ?? [])],
    free_text: freeText.value ?? ''
  });
  // Asked again a moment after the last edit. Its input is handed over, not read by the fetcher, so what is shown stays
  // until the new answer comes.
  let asked: typeof draft | null = null;
  const sent = new Resource(async (signal) => (asked ? getVoiceHintsSent(asked, signal) : null));
  $effect(() => {
    const now = draft;
    const wait = setTimeout(() => {
      asked = now;
      void sent.reload();
    }, 250);
    return () => clearTimeout(wait);
  });

  let typed = $state('');
  function addWord() {
    words.value = addHintWord(words.value ?? [], typed);
    typed = '';
  }
  const isOff = (name: string) => (namesOff.value ?? []).some((n) => sameHintWord(n, name));
  function setName(name: string, on: boolean) {
    const rest = (namesOff.value ?? []).filter((n) => !sameHintWord(n, name));
    namesOff.value = on ? rest : [...rest, name];
  }
</script>

{#snippet chip(label: string, remove: () => void)}
  <Badge variant="secondary" class="h-7 rounded-md pr-1 font-normal">
    {label}
    <button
      type="button"
      class="rounded p-0.5 text-muted-foreground hover:text-foreground"
      aria-label="Remove {label}"
      onclick={remove}><X size={12} /></button
    >
  </Badge>
{/snippet}

<Section title="Voice hints" class="font-sans">
  <div class="grid grid-cols-1 gap-x-8 gap-y-4 md:grid-cols-2">
    <div class="grid min-w-0 grid-cols-1 content-start gap-4">
      {#if choices.error}<span class="text-xs text-destructive">{choices.error}</span>{/if}
      <Field label={languages.label} help={languages.hint} anchor="llm.voice_hints.languages">
        <div class="flex flex-wrap items-center gap-1.5">
          {#each languages.value ?? [] as code (code)}
            {@render chip(
              languageName(code),
              () => (languages.value = (languages.value ?? []).filter((l) => l !== code))
            )}
          {/each}
          <PickSelect
            value=""
            options={languageOptions.filter((l) => !(languages.value ?? []).includes(l.value))}
            onchange={(v) => (languages.value = [...(languages.value ?? []), v])}
            placeholder="Add a language"
            label="a language"
            class="h-7 w-40 text-xs"
          />
        </div>
      </Field>

      <Field label={namesOff.label} help={namesOff.hint} anchor="llm.voice_hints.names_off">
        <div class="flex flex-wrap gap-1.5">
          {#each choices.data?.names ?? [] as name (name)}
            <Toggle
              variant="outline"
              size="sm"
              class="font-normal text-muted-foreground line-through data-[state=on]:border-primary data-[state=on]:bg-primary/10 data-[state=on]:text-foreground data-[state=on]:no-underline"
              bind:pressed={() => !isOff(name), (on) => setName(name, on)}>{name}</Toggle
            >
          {/each}
        </div>
      </Field>

      <Field label={words.label} help={words.hint} for="{uid}-words" anchor="llm.voice_hints.words">
        <div class="flex flex-wrap items-center gap-1.5">
          {#each words.value ?? [] as word (word)}
            {@render chip(word, () => (words.value = (words.value ?? []).filter((w) => w !== word)))}
          {/each}
          <Input
            id="{uid}-words"
            class="h-7 w-40 text-xs"
            placeholder="Add a word"
            maxlength={80}
            bind:value={typed}
            onblur={() => typed.trim() && addWord()}
            onkeydown={(e) => {
              if (e.key !== 'Enter') return;
              e.preventDefault();
              addWord();
            }}
          />
        </div>
      </Field>

      <Field label={freeText.label} help={freeText.hint} for="{uid}-text" anchor="llm.voice_hints.free_text">
        <Textarea
          id="{uid}-text"
          rows={3}
          maxlength={1000}
          bind:value={() => freeText.value ?? '', (v) => (freeText.value = v)}
        />
      </Field>
    </div>

    <div
      class="grid min-w-0 grid-cols-1 content-start gap-3 rounded-md border border-border/50 bg-card/30 p-3"
      aria-live="polite"
    >
      <SectionLabel level={4}>{sent.data?.model ? `What is sent to ${sent.data.model}` : 'What is sent'}</SectionLabel>
      {#if sent.error}<p class="text-xs text-destructive">{sent.error}</p>{/if}
      {#if sent.data?.model}
        <dl class="grid gap-2 text-xs">
          {#each sent.data.fields as field (field.name)}
            <div class="grid gap-0.5">
              <dt class="font-mono text-muted-foreground">{field.name}</dt>
              <dd class="font-mono break-words whitespace-pre-wrap">
                {Array.isArray(field.value) ? field.value.join(', ') : field.value}
              </dd>
            </div>
          {:else}
            <p class="text-muted-foreground">Nothing beside the voice message</p>
          {/each}
        </dl>
        {#each sent.data.not_sent as line (line)}
          <p class="text-xs text-warning">{line}</p>
        {/each}
      {:else if sent.data}
        <p class="text-xs text-muted-foreground">Pick a voice message model above</p>
      {/if}
    </div>
  </div>
</Section>
