import type { CharacterResolvedPayload } from '$lib/api/characters';

/** Whether this character can speak its replies, per admin ``GET /characters/:id/resolved`` — same basis as
 *  ``CharacterResolvedBlock`` voice section. */
export function characterResolvedCanSpeak(resolved: CharacterResolvedPayload | null): boolean {
  return resolved !== null && !resolved.voice_disabled && resolved.voice_applied !== null;
}

/** Why no reply comes with a voice, beside how Hiro replies (aligned with character page copy); '' when one can. */
export function characterResolvedNoVoice(resolved: CharacterResolvedPayload | null, error: string | null): string {
  if (error?.trim()) return error;
  if (!resolved) return 'Could not load the voice configuration.';
  if (resolved.voice_disabled) {
    return 'Voice replies are disabled in workspace preferences — nothing is spoken for agent replies.';
  }
  if (!resolved.voice_applied) {
    // Phase 7b step 5: a character's voice profiles, then Hiro's voice (Settings → Hiro).
    return "No voice resolved. Pick Hiro's voice in Settings → Hiro, and set the speech provider's key.";
  }
  return '';
}
