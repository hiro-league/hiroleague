import { describe, expect, it } from 'vitest';
import { PREFERENCES_FIELD_SCHEMA } from '$lib/api/preferences-field-schema';
import { PREFERENCE_FIELD_ORDER } from './preferences-tabs';
import {
  buildPrefSearchIndex,
  countPrefMatchesByTab,
  filterPrefSearch,
  matchesPrefQuery,
  type PrefSearchEntry
} from './preferences-search-index';

const SAMPLE: PrefSearchEntry = {
  path: 'memory.search.enabled',
  title: 'Recall memories before each reply',
  tabId: 'agent',
  tabLabel: 'Agent',
  section: 'Agent memory'
};

describe('preferences search index', () => {
  it('builds entries from the real schema, excluding read-only / image-lab fields', () => {
    const index = buildPrefSearchIndex(PREFERENCES_FIELD_SCHEMA);
    const paths = new Set(index.map((e) => e.path));
    expect(paths.has('llm.chat_profile')).toBe(true);
    // Phase 7b step 5: Hiro's voice is a Settings field too (the rest of `voice.*` is the Catalog's).
    expect(paths.has('voice.hiro_profile')).toBe(true);
    expect(paths.has('memory.search.enabled')).toBe(true);
    // read-only enrichment + image-lab-only fields are not searchable
    expect(paths.has('knowledge.answering.model_resolved')).toBe(false);
    expect(paths.has('image_profiles')).toBe(false);
    // every entry carries a non-empty title, a resolved tab, and a tab label
    expect(index.every((e) => e.title.length > 0 && e.tabId && e.tabLabel.length > 0)).toBe(true);
    // sections resolve for the common cards
    const byPath = new Map(index.map((e) => [e.path, e]));
    expect(byPath.get('llm.vision_profile')?.section).toBe('Default models');
    expect(byPath.get('llm.chat_profile')).toMatchObject({ section: 'Model and voice', tabId: 'hiro' });
    expect(byPath.get('voice.hiro_profile')).toMatchObject({ section: 'Model and voice', tabId: 'hiro' });
    expect(byPath.get('memory.retrieval.prompts')?.section).toBe('Chat Retrieval Agent Model & Prompt');
    expect(byPath.get('knowledge.retrieval.top_k')?.section).toBe('Retrieval defaults');
    expect(byPath.get('graph.observability')?.section).toBe('Graph search & indexing');
    // every searchable field is assigned a section (so dropdown grouping + ordering are complete)
    const unsectioned = index.filter((e) => !e.section).map((e) => e.path);
    expect(unsectioned).toEqual([]);
  });

  it('matches case-insensitively by title or path, token-AND', () => {
    expect(matchesPrefQuery(SAMPLE, 'memories')).toBe(true);
    expect(matchesPrefQuery(SAMPLE, 'RECALL reply')).toBe(true); // both tokens present
    expect(matchesPrefQuery(SAMPLE, 'memory.search')).toBe(true); // path match
    expect(matchesPrefQuery(SAMPLE, 'recall zzz')).toBe(false); // one token missing
    expect(matchesPrefQuery(SAMPLE, '')).toBe(false);
  });

  it('orders matches by tab, and counts per tab', () => {
    const index = buildPrefSearchIndex(PREFERENCES_FIELD_SCHEMA);
    const matches = filterPrefSearch(index, 'model');
    expect(matches.length).toBeGreaterThan(0);
    // sorted by tab order: models(0) ≤ agent(1) ≤ graph-engine(2) ≤ knowledge(3)
    const order = ['models', 'agent', 'graph-engine', 'knowledge'];
    const idxs = matches.map((m) => order.indexOf(m.tabId));
    expect(idxs).toEqual([...idxs].sort((a, b) => a - b));
    const counts = countPrefMatchesByTab(matches);
    const total = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0);
    expect(total).toBe(matches.length);
  });

  it('PREFERENCE_FIELD_ORDER has unique, real schema paths', () => {
    expect(new Set(PREFERENCE_FIELD_ORDER).size).toBe(PREFERENCE_FIELD_ORDER.length);
    const bad = PREFERENCE_FIELD_ORDER.filter((p) => !(p in PREFERENCES_FIELD_SCHEMA));
    expect(bad).toEqual([]);
  });

  it('orders fields within a card by markup order, not schema order', () => {
    const index = filterPrefSearch(buildPrefSearchIndex(PREFERENCES_FIELD_SCHEMA), '.'); // every path has a dot
    const schemaOrder = Object.keys(PREFERENCES_FIELD_SCHEMA);
    let differ = 0;
    for (const section of new Set(index.map((e) => e.section))) {
      const paths = index.filter((e) => e.section === section).map((e) => e.path);
      expect(paths, String(section)).toEqual(PREFERENCE_FIELD_ORDER.filter((p) => paths.includes(p)));
      if (paths.join() !== schemaOrder.filter((p) => paths.includes(p)).join()) differ++;
    }
    expect(differ).toBeGreaterThan(0); // some card is laid out in an order of its own
  });

  it('returns nothing for a blank query', () => {
    const index = buildPrefSearchIndex(PREFERENCES_FIELD_SCHEMA);
    expect(filterPrefSearch(index, '   ')).toEqual([]);
  });
});
