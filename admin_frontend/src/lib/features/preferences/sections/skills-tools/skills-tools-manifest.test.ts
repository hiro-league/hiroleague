import { describe, expect, it } from 'vitest';
import { PREFERENCES_FIELD_SCHEMA } from '$lib/api/preferences-field-schema';
import {
  sectionForPreferencePath,
  tabForPreferencePath
} from '$lib/features/preferences/shared/preferences-tabs';
import {
  manifestFieldPaths,
  manifestSections
} from '$lib/features/preferences/widgets/manifest/manifest-types';
import { SKILLS_TOOLS_MANIFEST } from './skills-tools-manifest';

const paths = manifestFieldPaths(SKILLS_TOOLS_MANIFEST);

// Every editable field of the tab is shown.
const UNEXPOSED: string[] = [];

describe('skills and tools manifest', () => {
  it('covers exactly the editable skills-and-tools-tab paths (manifest + intentionally-unexposed)', () => {
    const tabPaths = new Set(
      Object.values(PREFERENCES_FIELD_SCHEMA)
        .filter((m) => !m.readOnly && !m.preferencesSaveSkip)
        .map((m) => m.path)
        .filter((p) => tabForPreferencePath(p) === 'skills-tools')
    );
    expect(new Set([...paths, ...UNEXPOSED])).toEqual(tabPaths);
  });

  it('every manifest path is a real, unique, editable field on the skills and tools tab', () => {
    expect(new Set(paths).size).toBe(paths.length);
    for (const p of paths) {
      const meta = PREFERENCES_FIELD_SCHEMA[p];
      expect(meta, p).toBeTruthy();
      expect(Boolean(meta.readOnly || meta.preferencesSaveSkip), p).toBe(false);
      expect(tabForPreferencePath(p), p).toBe('skills-tools');
    }
  });

  it('UNEXPOSED entries are real skills-and-tools-tab fields genuinely absent from the manifest', () => {
    for (const p of UNEXPOSED) {
      expect(PREFERENCES_FIELD_SCHEMA[p], p).toBeTruthy();
      expect(tabForPreferencePath(p), p).toBe('skills-tools');
      expect(paths.includes(p), p).toBe(false);
    }
  });

  it('manifest section labels match the search-index sectioning rules', () => {
    const sections = manifestSections(SKILLS_TOOLS_MANIFEST);
    for (const p of paths) {
      expect(sectionForPreferencePath(p), p).toBe(sections[p]);
    }
  });
});
