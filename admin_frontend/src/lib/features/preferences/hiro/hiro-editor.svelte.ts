// Settings, Hiro: the default character's photo, name and texts, saved by the characters' routes. The page makes it, so
// its one Save, Reset and "Discard unsaved changes?" cover these edits and the preferences alike.
import { getCharacter, getCharacterResolved, listCharacters, updateCharacter, type CharacterDetail } from '$lib/api/characters';
import { profileNames } from '$lib/catalog/hiro-jobs';
import { formFromCharacter, type CharacterForm } from '$lib/features/characters/shared/characters-pure';
import { createCharactersPhotoCrop } from '$lib/features/characters/state/characters-photo-crop.svelte';
import { Action } from '$kit/state/action.svelte';
import { Draft } from '$kit/state/draft.svelte';
import { Resource } from '$kit/state/resource.svelte';
import type { ToastKind } from '$kit/ui/toast.svelte';
import { hiroSaveBody } from './hiro-save';

/** Hiro as saved, and the names of the profiles it holds itself ('' for none). */
type HiroNow = { character: CharacterDetail; aiProfiles: string; voiceProfiles: string };

async function readHiro(): Promise<HiroNow> {
  const rows = await listCharacters();
  const id = rows.find((c) => c.is_default)?.id;
  if (!id) throw new Error("Hiro's character is missing.");
  const character = await getCharacter(id);
  const ai = character.ai_profiles ?? [];
  const voice = character.voice_profiles ?? [];
  if (!ai.length && !voice.length) return { character, aiProfiles: '', voiceProfiles: '' };
  const { ai_rows, voice_rows } = await getCharacterResolved(id);
  const named = (list: { profile_id: string; label: string | null }[]) => list.map((r) => ({ id: r.profile_id, name: r.label }));
  return { character, aiProfiles: profileNames(ai, named(ai_rows)), voiceProfiles: profileNames(voice, named(voice_rows)) };
}

/** Hiro's own texts, each opened in the prompt editor. */
export type HiroText = 'prompt' | 'backstory' | 'reaching_out';

export class HiroEditor {
  /** Hiro as saved, read each time the tab opens. */
  readonly now: Resource<HiroNow | null>;
  /** The edits. The page asks before they are lost, so the draft doesn't. */
  readonly form = new Draft<CharacterForm | null>(null, { guard: false, save: (form) => this.#persist(form) });
  readonly photo: ReturnType<typeof createCharactersPhotoCrop>;
  readonly #upload = new Action();
  readonly #text = new Action();
  readonly #notify: (kind: ToastKind, message: string) => void;

  /** `open`: whether the tab shows. */
  constructor(open: () => boolean, notify: (kind: ToastKind, message: string) => void) {
    this.#notify = notify;
    this.now = new Resource(async () => {
      if (!open()) return null;
      const now = await readHiro();
      this.form.load(formFromCharacter(now.character));
      return now;
    });
    this.photo = createCharactersPhotoCrop({
      getCharacterId: () => this.now.data?.character.id ?? '',
      notify,
      work: this.#upload,
      onAfterPhotoUpload: () => this.now.reload()
    });
  }

  get dirty(): boolean {
    return this.form.dirty;
  }

  /** A save, a text or a photo on its way. */
  get busy(): boolean {
    return this.form.action.busy || this.#upload.busy || this.#text.busy;
  }

  /** The core keeps the old name when none is given, so an empty one isn't sent. */
  readonly nameMissing = $derived(this.form.value !== null && !this.form.value.name.trim());

  get canSave(): boolean {
    return this.dirty && !this.busy && !this.nameMissing;
  }

  undo = () => this.form.undo();

  save = async () => {
    if (await this.form.save()) this.#notify('success', 'Hiro saved.');
    else this.#notify('error', this.form.action.error);
  };

  /** Drop the profiles Hiro holds itself, so the ones picked in AI Models & Profiles answer and speak (kept by Save). */
  dropOwnProfiles = () => {
    if (!this.form.value) return;
    this.form.value.ai_profiles = [];
    this.form.value.voice_profiles = [];
  };

  /** Save one of Hiro's texts at once, as every prompt in Settings is; the tab's other edits wait for its Save. */
  saveText = async (field: HiroText, text: string): Promise<boolean> => {
    const saved = this.now.data?.character;
    if (!saved || !this.form.value) return false;
    await this.#text.run(async () => {
      const answer = await updateCharacter(saved.id, hiroSaveBody(saved, { ...formFromCharacter(saved), [field]: text }));
      for (const warning of answer.warnings) this.#notify('warning', warning);
      if (this.form.value) this.form.value[field] = text;
      this.form.load(formFromCharacter(answer.character));
      await this.now.reload();
    });
    if (this.#text.error) this.#notify('error', this.#text.error);
    else this.#notify('success', 'Hiro saved.');
    return !this.#text.error;
  };

  async #persist(form: CharacterForm | null): Promise<CharacterForm | null> {
    const saved = this.now.data?.character;
    if (!saved || !form) return form;
    const answer = await updateCharacter(saved.id, hiroSaveBody(saved, form));
    for (const warning of answer.warnings) this.#notify('warning', warning);
    await this.now.reload();
    return formFromCharacter(answer.character);
  }
}
