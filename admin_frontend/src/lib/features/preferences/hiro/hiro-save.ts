// What Settings, Hiro sends when it saves: the character's routes take the whole character, so what the tab doesn't
// edit is sent as "unchanged". Pure, with tests.
import type { CharacterDetail, CharacterSaveBody } from '$lib/api/characters';
import { characterSaveBody, formFromCharacter, type CharacterForm } from '$lib/features/characters/shared/characters-pure';

/** A profile list's JSON for the save: '' leaves the stored list as it is. */
const listJson = (before: string[], now: string[]): string =>
  before.join('\n') === now.join('\n') ? '' : JSON.stringify(now);

/** The body that saves Hiro's edits. The profile lists go only when the person cleared them here, the extras never. */
export function hiroSaveBody(saved: CharacterDetail, form: CharacterForm): CharacterSaveBody {
  const before = formFromCharacter(saved);
  return {
    ...characterSaveBody(saved.id, form),
    ai_profiles_json: listJson(before.ai_profiles, form.ai_profiles),
    voice_profiles_json: listJson(before.voice_profiles, form.voice_profiles),
    extras_json: ''
  };
}
