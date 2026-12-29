import { describe, expect, it } from 'vitest';
import {
  DEFAULT_CHANNELS,
  DEFAULT_CHAT,
  DEFAULT_GRAPH,
  DEFAULT_KNOWLEDGE,
  DEFAULT_MEMORY_EXTRACTION,
  DEFAULT_MEMORY_SEARCH,
  DEFAULT_LIMITS,
  DEFAULT_REMINDERS,
  normalizeWorkspacePreferences,
  type WorkspacePreferences
} from '$lib/api/preferences';
import {
  cloneWorkspacePreferences,
  editsForSave,
  preferencesAreDirty
} from './preferences-edits';
import { PREFERENCES_FIELD_SCHEMA } from '$lib/api/preferences-field-schema';

const FIELD_SCHEMA = PREFERENCES_FIELD_SCHEMA;

function diffEdits(baseline: WorkspacePreferences, draft: WorkspacePreferences) {
  return editsForSave(baseline, draft, FIELD_SCHEMA);
}

function isDirty(baseline: WorkspacePreferences, draft: WorkspacePreferences) {
  return preferencesAreDirty(baseline, draft, FIELD_SCHEMA);
}

function makePrefs(overrides?: Partial<WorkspacePreferences>): WorkspacePreferences {
  const base: WorkspacePreferences = {
    version: 1,
    llm: {
      chat_profile: null,
      background_profile: null,
      vision_profile: null,
      listen_profile: null,
      voice_hints: { names_off: [], words: [], free_text: '' },
      http_keepalive_s: 300,
      request_timeout_s: 180,
      max_retries: 2,
      default_image_gen: null,
      default_image_profile: 'image_playground'
    },
    media: {
      input: { voice: true, image: true, video: false, file: true },
      output: { voice: true, image: false, video: false, file: true }
    },
    memory: {
      enabled: true,
      user_name: '',
      search: { ...DEFAULT_MEMORY_SEARCH },
      extraction: { ...DEFAULT_MEMORY_EXTRACTION },
      retrieval: {
        prompts: { chat: { label: 'Chat', locked: true, prompt: '' } },
        active_prompt_id: 'chat',
        limits: {
          max_agent_turns: 4,
          max_parallel_searches: 3,
          limit_default: 20,
          limit_min: 10,
          limit_max: 40,
          hops_max: 3
        },
        profile: null,
        render: {
          show_event_time: true,
          show_expired_at: false,
          show_superseded: false,
          max_elements_per_kind: 30,
          max_fact_chars: 240,
          max_episode_chars: 300,
          max_summary_chars: 400
        }
      },
      person: { enabled: true, profile: null, prompt: '', extraction_turns: 8, short_term_size: 30, over_kept_days: 30, new_items_per_run: 5 }
    },
    knowledge: { ...DEFAULT_KNOWLEDGE },
    graph: { ...DEFAULT_GRAPH },
    chat: { ...DEFAULT_CHAT },
    channels: { ...DEFAULT_CHANNELS },
    reminders: { ...DEFAULT_REMINDERS },
    limits: { ...DEFAULT_LIMITS },
    initiation: { wake_every_min: 60, wakes_kept_days: 30, profile: null, prompt: '' },
    logs: { keep_conversation_text: false, folder_limit_mb: 2048, langsmith: false },
    features: { off: [] },
    image_profiles: {},
    // Phase 7a: AI profiles + uses (edited by the Catalog's AI tabs, never by the Preferences page).
    ai: {
      profiles: {
        'hiro-chat': {
          label: "Hiro's chat",
          model: 'openai:gpt-4',
          thinking: null,
          temperature: 0.3,
          max_tokens: 2048,
          num_ctx: null,
          instructions: '',
          max_cost_day: 1,
          max_per_hour: null,
          at_once: 1,
          warn_near_limit: true,
          fallback: null,
          preset: 'chat'
        }
      },
      uses: {},
      local_servers: {},
      folders: {},
      plans: {}
    },
    voice: { profiles: {}, uses: {}, hiro_profile: null, replies_with: 'same', emoji: 'written', clip_cache_mb: 200 },
    embedding: { profiles: {}, uses: {} },
    rerank: { profiles: {}, uses: {} },
    decision: { profiles: {} },
    listen: { profiles: {} },
    feelings: { way: 'mind', profile: null, time_limit_s: 3, min_probability: 0.1, min_probability_extras: 0.2, strip_every: 4, action_every: 6,
      react_feeling: true, react_action: true, reply_feeling: true, reply_action: true,
      whatsapp_face_strength: 0.7 }
  };
  return normalizeWorkspacePreferences({ ...base, ...overrides });
}

describe('editsForSave', () => {
  it('returns no edits when baseline and draft match', () => {
    const prefs = makePrefs();
    expect(diffEdits(prefs, cloneWorkspacePreferences(prefs))).toEqual({});
    expect(isDirty(prefs, cloneWorkspacePreferences(prefs))).toBe(false);
  });

  it('emits a leaf path for a scalar change', () => {
    const baseline = makePrefs();
    const draft = cloneWorkspacePreferences(baseline);
    draft.memory.user_name = 'Misho';
    expect(diffEdits(baseline, draft)).toEqual({ 'memory.user_name': 'Misho' });
  });

  it('coerces a cleared pick to null', () => {
    const baseline = makePrefs();
    baseline.llm.listen_profile = 'listen';
    const draft = cloneWorkspacePreferences(baseline);
    draft.llm.listen_profile = '';
    expect(diffEdits(baseline, draft)).toEqual({ 'llm.listen_profile': null });
  });

  // Phase 7b step 5: a job's AI-profile field is a plain nullable leaf — picking and clearing it
  // PATCH just that path, and the AI profiles themselves (save-skipped `ai`) never ride along.
  it("sends a job's AI-profile pick as one leaf path, never the profiles", () => {
    const baseline = makePrefs();
    const draft = cloneWorkspacePreferences(baseline);
    draft.llm.chat_profile = 'hiro-chat';
    draft.memory.retrieval.profile = 'hiro-chat';
    expect(diffEdits(baseline, draft)).toEqual({
      'llm.chat_profile': 'hiro-chat',
      'memory.retrieval.profile': 'hiro-chat'
    });
    const cleared = cloneWorkspacePreferences(draft);
    cleared.llm.chat_profile = null;
    expect(diffEdits(draft, cleared)).toEqual({ 'llm.chat_profile': null });
    cleared.ai.profiles['hiro-chat'].temperature = 0.9;
    expect(Object.keys(diffEdits(draft, cleared))).toEqual(['llm.chat_profile']);
  });

  it("sends Hiro's voice pick as one leaf path", () => {
    const baseline = makePrefs();
    const draft = cloneWorkspacePreferences(baseline);
    draft.voice.hiro_profile = 'hiro-voice';
    expect(diffEdits(baseline, draft)).toEqual({ 'voice.hiro_profile': 'hiro-voice' });
  });

  it('coerces a cleared reranker profile pick to null', () => {
    const baseline = makePrefs();
    baseline.graph.reranker.profile = 'voyage';
    const draft = cloneWorkspacePreferences(baseline);
    draft.graph.reranker.profile = '';
    expect(diffEdits(baseline, draft)).toEqual({ 'graph.reranker.profile': null });
  });

  it('sends memory.retrieval.prompts as one whole-object path', () => {
    const baseline = makePrefs();
    const draft = cloneWorkspacePreferences(baseline);
    draft.memory.retrieval.prompts.custom = {
      label: 'Custom',
      locked: false,
      prompt: 'Search in parallel when plural.'
    };
    const payload = diffEdits(baseline, draft);
    expect(Object.keys(payload)).toEqual(['memory.retrieval.prompts']);
    expect(payload['memory.retrieval.prompts']).toEqual(draft.memory.retrieval.prompts);
  });

  it('picks up retrieval limits edits', () => {
    const baseline = makePrefs();
    const draft = cloneWorkspacePreferences(baseline);
    draft.memory.retrieval.limits = {
      max_agent_turns: 6,
      max_parallel_searches: 4,
      limit_default: 25,
      limit_min: 12,
      limit_max: 45,
      hops_max: 2
    };
    draft.memory.retrieval.active_prompt_id = 'chat';
    expect(diffEdits(baseline, draft)).toEqual({
      'memory.retrieval.limits.max_agent_turns': 6,
      'memory.retrieval.limits.max_parallel_searches': 4,
      'memory.retrieval.limits.limit_default': 25,
      'memory.retrieval.limits.limit_min': 12,
      'memory.retrieval.limits.limit_max': 45,
      'memory.retrieval.limits.hops_max': 2
    });
  });

  it('ignores read-only resolved fields', () => {
    const baseline = makePrefs();
    const draft = cloneWorkspacePreferences(baseline);
    draft.knowledge.answering.model_resolved = 'openai:gpt-4';
    draft.knowledge.embedder_profile_locked = true;
    expect(diffEdits(baseline, draft)).toEqual({});
  });

  it('ignores image profile and llm image defaults not edited in preferences UI', () => {
    const baseline = makePrefs();
    const draft = cloneWorkspacePreferences(baseline);
    draft.llm.default_image_gen = 'cloudflare:flux';
    draft.image_profiles = {
      image_playground: {
        label: 'Playground',
        locked: true,
        model: null,
        steps: 4,
        size: '1024x1024',
        style_prefix: '',
        style_suffix: '',
        seed: null,
        max_cost_day: 1
      }
    };
    expect(diffEdits(baseline, draft)).toEqual({});
  });

  it('picks up nested graph and knowledge changes without manual enumeration', () => {
    const baseline = makePrefs();
    const draft = cloneWorkspacePreferences(baseline);
    // Changed relative to the baseline: the defaults moved (k_hop 2, tools_enabled false) and
    // the old fixed values no longer differed from them, so nothing showed up as edited.
    const kHop = baseline.graph.k_hop + 1;
    const toolsEnabled = !baseline.chat.tools_enabled;
    draft.graph.k_hop = kHop;
    draft.knowledge.retrieval.top_k = 12;
    draft.chat.tools_enabled = toolsEnabled;
    expect(diffEdits(baseline, draft)).toEqual({
      'graph.k_hop': kHop,
      'knowledge.retrieval.top_k': 12,
      'chat.tools_enabled': toolsEnabled
    });
  });

  it('emits media modality paths', () => {
    const baseline = makePrefs();
    const draft = cloneWorkspacePreferences(baseline);
    draft.media.input.video = true;
    draft.media.output.image = true;
    expect(diffEdits(baseline, draft)).toEqual({
      'media.input.video': true,
      'media.output.image': true
    });
  });

  it('never emits undefined for sparse draft keys', () => {
    const baseline = makePrefs();
    const draft = cloneWorkspacePreferences(baseline);
    delete (draft.memory as unknown as Record<string, unknown>).user_name;
    const payload = diffEdits(baseline, draft);
    expect(Object.keys(payload)).toEqual([]);
    expect(isDirty(baseline, draft)).toBe(false);
    for (const value of Object.values(payload)) {
      expect(value).not.toBe(undefined);
    }
  });

  it('coerces a removed nullable key to null', () => {
    const baseline = makePrefs();
    baseline.llm.listen_profile = 'listen';
    const draft = cloneWorkspacePreferences(baseline);
    delete (draft.llm as unknown as Record<string, unknown>).listen_profile;
    expect(diffEdits(baseline, draft)).toEqual({ 'llm.listen_profile': null });
    expect(isDirty(baseline, draft)).toBe(true);
  });

  it('throws for an unknown draft path', () => {
    const baseline = makePrefs();
    const draft = cloneWorkspacePreferences(baseline);
    (draft.graph as unknown as Record<string, unknown>).unknown_field = 'nope';
    expect(() => diffEdits(baseline, draft)).toThrow(/Unknown preference path "graph\.unknown_field"/);
  });
});
