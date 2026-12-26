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
import { switchableFeatures } from '$lib/shell/features';
import { FEATURES_MANIFEST } from './features-manifest';

const paths = manifestFieldPaths(FEATURES_MANIFEST);

// Every editable field of the tab is shown.
const UNEXPOSED: string[] = [];

describe('features manifest', () => {
  it('covers exactly the editable features-tab paths (manifest + intentionally-unexposed)', () => {
    const tabPaths = new Set(
      Object.values(PREFERENCES_FIELD_SCHEMA)
        .filter((m) => !m.readOnly && !m.preferencesSaveSkip)
        .map((m) => m.path)
        .filter((p) => tabForPreferencePath(p) === 'features')
    );
    expect(new Set([...paths, ...UNEXPOSED])).toEqual(tabPaths);
  });

  it('every manifest path is a real, unique, editable field on the features tab', () => {
    expect(new Set(paths).size).toBe(paths.length);
    for (const p of paths) {
      const meta = PREFERENCES_FIELD_SCHEMA[p];
      expect(meta, p).toBeTruthy();
      expect(Boolean(meta.readOnly || meta.preferencesSaveSkip), p).toBe(false);
      expect(tabForPreferencePath(p), p).toBe('features');
    }
  });

  it('UNEXPOSED entries are real features-tab fields genuinely absent from the manifest', () => {
    for (const p of UNEXPOSED) {
      expect(PREFERENCES_FIELD_SCHEMA[p], p).toBeTruthy();
      expect(tabForPreferencePath(p), p).toBe('features');
      expect(paths.includes(p), p).toBe(false);
    }
  });

  it('has a card with its switch first for each feature the owner may switch', () => {
    for (const { id } of switchableFeatures()) {
      const card = FEATURES_MANIFEST.cards.find((c) => c.id === id);
      expect(card?.body[0], id).toMatchObject({ kind: 'custom', component: `${id}Switch` });
    }
  });

  it('manifest section labels match the search-index sectioning rules', () => {
    const sections = manifestSections(FEATURES_MANIFEST);
    for (const p of paths) {
      expect(sectionForPreferencePath(p), p).toBe(sections[p]);
    }
  });
});
