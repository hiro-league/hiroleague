import { describe, expect, it } from 'vitest';
import type { VoiceCatalog, VoiceProfileFields, VoiceProfileRow } from '$lib/api/voice';
import { onModel, partOf, standInOf } from './voice-rules';

const catalog = {
  providers: { google: { name: 'Google', prompt: '{style}' }, elevenlabs: { name: 'ElevenLabs', prompt: '[{style}]' } }
} as unknown as VoiceCatalog;
const gemini: VoiceProfileFields = {
  label: 'Hiro',
  model: 'google:gemini-3.8-flash-tts',
  voice: 'kore',
  voice_label: 'Kore',
  style: 'Warm',
  prompt: 'My notes. {style}',
  fallback: null,
  max_cost_day: 1
};
const row = (id: string, provider: string) => ({ id, provider }) as VoiceProfileRow;

describe('another speech model', () => {
  it('of the same provider keeps everything', () => {
    expect(onModel(gemini, 'google:lite', { catalog, standIn: 'x' })).toEqual({ ...gemini, model: 'google:lite' });
  });

  it("of another provider takes that provider's prompt, no voice yet, and a stand-in", () => {
    const eleven = onModel(gemini, 'elevenlabs:eleven_v4', { catalog, standIn: 'g' });
    expect(eleven).toEqual({ ...gemini, model: 'elevenlabs:eleven_v4', voice: '', voice_label: '', prompt: '[{style}]', fallback: 'g' });
    // Back again: what it had there
    expect(onModel(eleven, gemini.model, { catalog, standIn: 'g', before: partOf(gemini) })).toEqual({ ...gemini, fallback: 'g' });
  });

  it('keeps the stand-in the person picked', () => {
    expect(onModel({ ...gemini, fallback: 'mine' }, 'elevenlabs:eleven_v4', { catalog, standIn: 'g' }).fallback).toBe('mine');
  });
});

describe('the stand-in', () => {
  const profiles = [row('eleven', 'elevenlabs'), row('door', 'google'), row('hiro', 'google')];
  it("is Hiro's own Gemini voice, else the first, never the profile itself", () => {
    expect(standInOf(profiles, 'hiro', null)).toBe('hiro');
    expect(standInOf(profiles, 'eleven', null)).toBe('door');
    expect(standInOf(profiles, 'hiro', 'hiro')).toBe('door');
    expect(standInOf([profiles[0]], null, null)).toBeNull();
  });
});
