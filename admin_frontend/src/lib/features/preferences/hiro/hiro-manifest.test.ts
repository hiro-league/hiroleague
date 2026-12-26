import { describe, expect, it } from 'vitest';
import { PREFERENCES_FIELD_SCHEMA } from '$lib/api/preferences-field-schema';
import { sectionForPreferencePath, tabForPreferencePath } from '$lib/features/preferences/shared/preferences-tabs';
import { manifestFieldPaths } from '$lib/features/preferences/widgets/manifest/manifest-types';
import { HIRO_MANIFEST } from './hiro-manifest';

describe("Hiro's manifest", () => {
  it('holds every preference the tab map gives the Hiro tab, each once', () => {
    const mine = Object.values(PREFERENCES_FIELD_SCHEMA)
      .filter((m) => !m.readOnly && !m.preferencesSaveSkip && tabForPreferencePath(m.path) === 'hiro')
      .map((m) => m.path);
    expect([...manifestFieldPaths(HIRO_MANIFEST)].sort()).toEqual(mine.sort());
  });

  it('is what the Settings search finds them under', () => {
    expect(sectionForPreferencePath('llm.chat_profile')).toBe('Model and voice');
    expect(sectionForPreferencePath('voice.hiro_profile')).toBe('Model and voice');
    expect(sectionForPreferencePath('feelings.way')).toBe("Hiro's face");
  });
});
