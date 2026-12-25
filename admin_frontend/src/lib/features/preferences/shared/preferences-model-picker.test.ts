import { describe, expect, it } from 'vitest';
import {
  DEFAULT_GRAPH,
  DEFAULT_KNOWLEDGE,
  DEFAULT_LIMITS,
  DEFAULT_REMINDERS,
  type WorkspacePreferences
} from '$lib/api/preferences';
import { applyModelIdToDraft } from './preferences-model-picker';

function makeDraft(): WorkspacePreferences {
  return {
    version: 1,
    llm: {
      chat_profile: null,
      background_profile: null,
      vision_profile: null,
      stt_max_cost_day: 1,
      default_stt: null,
      voice_hints: { languages: [], names_off: [], words: [], free_text: '' },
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
      search: { enabled: true },
      extraction: {
        enabled: true,
        window_turns: 4,
        chunk_min_tokens: 1000,
        session_gap_minutes: 120,
        idle_flush_hours: 12,
        instructions: ''
      },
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
      person: { profile: null, prompt: '', extraction_turns: 8, short_term_size: 30, over_kept_days: 30, new_items_per_run: 5 }
    },
    knowledge: {
      ...DEFAULT_KNOWLEDGE,
      embedder_profile_locked: false
    },
    graph: { ...DEFAULT_GRAPH },
    chat: {
      instructions: '',
      manners: '',
      max_messages: 6,
      cite_sources: false,
      tools_enabled: true,
      tools_off: [],
      skills_off: [],
      max_tool_rounds: 10,
      turn_time_limit_s: 120,
      answer_window_min: 10,
      trying_hours: 10,
      preferred_answering_language: 'en'
    },
    channels: {
      send_time_limit_s: 30,
      restart_first_s: 1,
      restart_longest_s: 60,
      slow_restart_first_s: 30,
      slow_restart_longest_s: 600,
      restarts_before_giving_up: 5,
      silent_after_s: 60,
      core_stuck_after_min: 10
    },
    image_profiles: {},
    // Phase 7a: AI profiles + uses (edited by the Catalog's AI tabs, never by the Preferences page).
    ai: { profiles: {}, uses: {}, local_servers: {}, folders: {}, plans: {} },
    voice: { profiles: {}, uses: {}, hiro_profile: null, clip_cache_mb: 200 },
    embedding: { profiles: {}, uses: {} },
    rerank: { profiles: {}, uses: {} },
    decision: { profiles: {} },
    feelings: { way: 'mind', profile: null, time_limit_s: 3, min_probability: 0.1, min_probability_extras: 0.2, strip_every: 4, action_every: 6,
      react_feeling: true, react_action: true, reply_feeling: true, reply_action: true,
      whatsapp_face_strength: 0.7 },
    reminders: { ...DEFAULT_REMINDERS },
    limits: { ...DEFAULT_LIMITS },
    initiation: { wake_every_min: 60, wakes_kept_days: 30, profile: null, prompt: '' },
    logs: { keep_conversation_text: false, folder_limit_mb: 2048, langsmith: false },
    features: { off: [] }
  };
}

describe('applyModelIdToDraft', () => {
  // Embedders and rerankers are profiles now (searchProfile fields): speech-to-text is the one model field.
  it('writes the speech-to-text model', () => {
    const draft = makeDraft();
    expect(applyModelIdToDraft(draft, 'llm.default_stt', 'openai:whisper-1')).toBe(true);
    expect(draft.llm.default_stt).toBe('openai:whisper-1');
  });
});
