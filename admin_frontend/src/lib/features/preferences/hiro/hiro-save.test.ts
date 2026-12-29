import { describe, expect, it } from 'vitest';
import type { CharacterDetail } from '$lib/api/characters';
import { formFromCharacter } from '$lib/features/characters/shared/characters-pure';
import { hiroSaveBody } from './hiro-save';

const hiro: CharacterDetail = {
  id: 'hiro',
  name: 'Hiro',
  description: 'The assistant',
  prompt: 'Be kind.',
  backstory: 'Born in a lab.',
  reaching_out: 'Say hello.',
  ai_profiles: ['fast', 'slow'],
  voice_profiles: ['warm'],
  emotions_enabled: true,
  extras: { tag: 1 }
};

describe('hiroSaveBody', () => {
  it('sends the texts, and leaves the profile lists and the extras as stored', () => {
    const form = { ...formFromCharacter(hiro), name: ' Hiro II ', prompt: 'Be brief.' };
    expect(hiroSaveBody(hiro, form)).toMatchObject({
      name: 'Hiro II',
      description: 'The assistant',
      prompt: 'Be brief.',
      backstory: 'Born in a lab.',
      reaching_out: 'Say hello.',
      emotions_enabled: true,
      ai_profiles_json: '',
      voice_profiles_json: '',
      extras_json: ''
    });
  });

  it('clears a profile list only when it was cleared in the tab', () => {
    const form = { ...formFromCharacter(hiro), ai_profiles: [] };
    expect(hiroSaveBody(hiro, form)).toMatchObject({ ai_profiles_json: '[]', voice_profiles_json: '' });
  });

  it('sends an emptied text as empty', () => {
    expect(hiroSaveBody(hiro, { ...formFromCharacter(hiro), prompt: '', backstory: '' })).toMatchObject({ prompt: '', backstory: '' });
  });
});
