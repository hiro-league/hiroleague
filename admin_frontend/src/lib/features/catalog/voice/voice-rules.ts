// What a voice profile becomes when its speech model changes, and which profiles can stand in for it. Pure.
import type { VoiceCatalog, VoiceProfileFields, VoiceProfileRow } from '$lib/api/voice';

export const providerOf = (model: string): string => model.split(':')[0];

/** What belongs to one provider alone: its voice, and the prompt written its way. */
export type ProviderPart = Pick<VoiceProfileFields, 'voice' | 'voice_label' | 'prompt'>;
export const partOf = ({ voice, voice_label, prompt }: VoiceProfileFields): ProviderPart => ({ voice, voice_label, prompt });

/** The profile on another speech model. Another provider has other voices and reads another prompt: the one it had there
 *  before (`before`), else none picked and that provider's own prompt. Gemini needs no stand-in; any other provider can
 *  run out of letters or be switched off, so it gets one when the profile names none. */
export function onModel(
  fields: VoiceProfileFields,
  model: string,
  known: { catalog: VoiceCatalog | null; standIn: string | null; before?: ProviderPart }
): VoiceProfileFields {
  const to = providerOf(model);
  if (to === providerOf(fields.model)) return { ...fields, model };
  const part = known.before ?? { voice: '', voice_label: '', prompt: known.catalog?.providers[to]?.prompt ?? '' };
  return { ...fields, model, ...part, fallback: fields.fallback ?? (to === 'google' ? null : known.standIn) };
}

/** The Gemini profile that stands in for another provider's: Hiro's own voice when it is one, else the first. */
export function standInOf(profiles: readonly VoiceProfileRow[], hiroProfile: string | null, self: string | null): string | null {
  const gemini = profiles.filter((p) => p.provider === 'google' && p.id !== self);
  return (gemini.find((p) => p.id === hiroProfile) ?? gemini[0])?.id ?? null;
}
