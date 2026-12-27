/**
 * Voices (Phase 7b) — `/api/voice/...` (hirocli `admin_svelte/routes/voice.py` over `tools/voice.py`).
 * Voice profiles are created, changed and deleted through the preferences API (`voice.profiles.<id>`,
 * like `ai.profiles`); these routes read them, list a provider's voices, design / add / delete our own at Google,
 * keep the clips a speech server in the home copies,
 * Try a profile (takes play from `/voice/clips/<id>.ogg`) and manage `voice.uses`.
 */
import { base } from '$app/paths';
import { api } from '$kit/api/client';
import { apiRequest } from './client';

export type VoiceSource = 'studio' | 'library' | 'mine';

/** A voice profile as preferences keep it (`voice.profiles.<id>`). */
export type VoiceProfileFields = {
  label: string;
  model: string; // catalog speech model, provider:model
  voice: string;
  voice_label: string;
  style: string;
  /** All the voice is told before the words, with places for {style}, {feeling} and {action}. */
  prompt: string;
  /** The profile that speaks when this one can't. */
  fallback: string | null;
  /** USD a day; past it the profile's clips are refused until midnight. null = no limit. */
  max_cost_day: number | null;
};

/** One row of `GET /voice/profiles`. */
export type VoiceProfileRow = VoiceProfileFields & {
  id: string;
  provider: string;
  line: string;
  /** Its provider still has the voice; null when not checked (the list unreadable). */
  voice_ok: boolean | null;
  used_by: string[]; // voice use keys, "home:speak"
};

export type ProviderVoice = {
  id: string;
  name: string;
  source: VoiceSource;
  language: string | null;
  accent: string | null;
  gender: string | null;
  pitch: string | null;
  persona: string | null;
  description: string | null;
  expires: string | null; // ISO; designed voices only
};

export type VoiceCatalog = {
  models: { id: string; provider: string; name: string; key_set: boolean }[];
  common_tags: string[];
  tag_groups: Record<string, string[]>;
  max_chars: number;
  design_languages: string[];
  /** Who can speak, by id: its name, and the prompt a profile on it starts with. */
  providers: Record<string, { name: string; prompt: string }>;
};

export type VoiceVoices = { voices: ProviderVoice[]; total: number; languages: { code: string; count: number }[] };

/** A clip made by Try it or a design (play it from `voiceClipUrl(id)`). */
export type VoiceClip = { id: string; seconds: number; bytes: number; took_s: number; cost_usd: number | null; cost_exact: boolean };

export type VoiceUseRow = { key: string; id: string; name: string; profile_id: string | null; status: 'ok' | 'removed' };
export type VoiceUses = { extensions: { extension: string; uses: VoiceUseRow[] }[] };

export type ClipCacheStats = { clips: number; bytes: number; hits: number; saved_usd: number; since: string | null; max_mb: number };

export const listVoiceProfiles = () => apiRequest<{ profiles: VoiceProfileRow[] }>('/voice/profiles', { timeoutMs: 60_000 });
export const getVoiceCatalog = () => apiRequest<VoiceCatalog>('/voice/catalog');

export function listVoices(q: {
  provider?: string;
  source?: VoiceSource;
  language?: string;
  gender?: string;
  q?: string;
  limit?: number;
  refresh?: boolean;
}): Promise<VoiceVoices> {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== '' && v !== false) params.set(k, String(v));
  return apiRequest<VoiceVoices>(`/voice/voices?${params}`, { timeoutMs: 60_000 });
}

/** A voice's sample, to play in an <audio> (the core makes a prebuilt voice's once and keeps it). */
export const voiceSampleUrl = (voiceId: string, provider = 'google') =>
  `${base}/api/voice/voices/${encodeURIComponent(voiceId)}/sample?provider=${encodeURIComponent(provider)}`;
export const voiceClipUrl = (clipId: string, download = false) =>
  `${base}/api/voice/clips/${encodeURIComponent(clipId)}.ogg${download ? '?download=true' : ''}`;

export const designVoice = (body: { name: string; description: string; language?: string; gender?: string }) =>
  // Google takes about 30 s to make a voice.
  apiRequest<{ voice: ProviderVoice; clip: VoiceClip }>('/voice/voices', { method: 'POST', body, timeoutMs: 240_000 });
export const addVoice = (voiceId: string) =>
  apiRequest<{ voice_id: string }>('/voice/voices/add', { method: 'POST', body: { voice_id: voiceId }, timeoutMs: 60_000 });
export const deleteVoice = (voiceId: string) =>
  apiRequest<{ voice_id: string }>(`/voice/voices/${encodeURIComponent(voiceId)}`, { method: 'DELETE', timeoutMs: 60_000 });

/** Keep a clip as a voice for the speech server in the home. */
export async function addVoiceClip(voice: { name: string; words: string; clip: File }): Promise<{ voice_id: string }> {
  const { name, words, clip } = voice;
  return apiRequest('/voice/saved-clips', { method: 'POST', body: { name, words, clip_b64: await base64Of(clip) }, timeoutMs: 60_000 });
}
export const deleteVoiceClip = (voiceId: string) =>
  apiRequest<{ voice_id: string }>(`/voice/saved-clips/${encodeURIComponent(voiceId)}`, { method: 'DELETE' });

const base64Of = (file: File) =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    // "data:audio/wav;base64,UklG…": what follows the comma
    reader.onload = () => resolve(String(reader.result).split(',')[1] ?? '');
    reader.onerror = () => reject(new Error("The file couldn't be read."));
    reader.readAsDataURL(file);
  });

export const tryVoice = (body: { text: string; profile_id?: string | null; draft?: VoiceProfileFields | null }) =>
  apiRequest<{ clip: VoiceClip }>('/voice/try', { method: 'POST', body, timeoutMs: 180_000 });
export const sendVoiceClip = (clipId: string, personId: string) =>
  apiRequest<{ sent: boolean; name: string }>(`/voice/clips/${encodeURIComponent(clipId)}/send`, {
    method: 'POST',
    body: { person_id: personId },
    timeoutMs: 70_000
  });

export const listVoiceUses = () => apiRequest<VoiceUses>('/voice/uses');
export const setVoiceUse = (key: string, profileId: string | null) =>
  apiRequest(`/voice/uses/${encodeURIComponent(key)}`, { method: 'PUT', body: { profile_id: profileId } });
export const getClipCache = () => apiRequest<ClipCacheStats>('/voice/clip-cache');

/** Each word's sounds (IPA), one per word, "" for a word with none: Hiro's mouth moves with them and the word being
 *  said lights in its subtitles (Hiro Row 1 - Body). Read by eSpeak NG in the core, any language; no AI. */
export const getWordSounds = (words: string[], signal?: AbortSignal) =>
  api<{ sounds: string[] }>('voice/sounds', { method: 'POST', body: { words }, signal });
