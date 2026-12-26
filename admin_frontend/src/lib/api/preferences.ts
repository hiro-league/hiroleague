import { apiRequest } from './client';
import { DEFAULT_WORKSPACE_PREFERENCES } from './generated/workspace-preferences.defaults';
import type { WorkspacePreferences } from './preferences-types';

export type {
  PromptProfile,
  ChatPreferences,
  GraphPreferences,
  ImageProfile,
  ImageProfile as ImageProfilePreference,
  KnowledgeAnsweringPreferences,
  KnowledgePreferences,
  KnowledgeRerankerPreferences,
  MemoryExtractionPreferences,
  MemorySearchPreferences,
  ModalityFlags,
  WorkspacePreferences
} from './preferences-types';

export const DEFAULT_MEMORY_SEARCH = DEFAULT_WORKSPACE_PREFERENCES.memory.search;
export const DEFAULT_MEMORY_EXTRACTION = DEFAULT_WORKSPACE_PREFERENCES.memory.extraction;
export const DEFAULT_KNOWLEDGE = DEFAULT_WORKSPACE_PREFERENCES.knowledge;
export const DEFAULT_GRAPH = DEFAULT_WORKSPACE_PREFERENCES.graph;
export const DEFAULT_CHAT = DEFAULT_WORKSPACE_PREFERENCES.chat;
export const DEFAULT_CHANNELS = DEFAULT_WORKSPACE_PREFERENCES.channels;
export const DEFAULT_REMINDERS = DEFAULT_WORKSPACE_PREFERENCES.reminders;
export const DEFAULT_LIMITS = DEFAULT_WORKSPACE_PREFERENCES.limits;

/** Fill nested blocks when loading older preferences.json payloads or partial API data. */
export function normalizeWorkspacePreferences(prefs: WorkspacePreferences): WorkspacePreferences {
  const defaults = DEFAULT_WORKSPACE_PREFERENCES;
  return {
    ...defaults,
    ...prefs,
    llm: { ...defaults.llm, ...prefs.llm },
    media: {
      input: { ...defaults.media.input, ...prefs.media?.input },
      output: { ...defaults.media.output, ...prefs.media?.output }
    },
    memory: {
      ...defaults.memory,
      ...prefs.memory,
      user_name: prefs.memory?.user_name ?? defaults.memory.user_name,
      search: { ...defaults.memory.search, ...prefs.memory?.search },
      extraction: { ...defaults.memory.extraction, ...prefs.memory?.extraction }
    },
    knowledge: {
      ...defaults.knowledge,
      ...prefs.knowledge,
      embedder_profile_locked: prefs.knowledge?.embedder_profile_locked,
      chunking: {
        ...defaults.knowledge.chunking,
        ...prefs.knowledge?.chunking,
        markdown: {
          ...defaults.knowledge.chunking.markdown,
          ...prefs.knowledge?.chunking?.markdown
        }
      },
      retrieval: {
        ...defaults.knowledge.retrieval,
        ...prefs.knowledge?.retrieval,
        reranker: {
          ...defaults.knowledge.retrieval.reranker,
          ...prefs.knowledge?.retrieval?.reranker
        }
      },
      answering: { ...defaults.knowledge.answering, ...prefs.knowledge?.answering },
      rewrite: { ...defaults.knowledge.rewrite, ...prefs.knowledge?.rewrite }
    },
    graph: {
      ...defaults.graph,
      ...prefs.graph,
      reranker: {
        ...defaults.graph.reranker,
        ...prefs.graph?.reranker
      },
      view: {
        ...defaults.graph.view,
        ...prefs.graph?.view
      }
    },
    chat: { ...defaults.chat, ...prefs.chat },
    image_profiles: prefs.image_profiles ?? defaults.image_profiles
  };
}

export type PreferenceSection = {
  key: string;
  label: string;
  description: string;
};

export type PreferencesPayload = {
  preferences: WorkspacePreferences;
  sections: PreferenceSection[];
  // Dotted preference path → built-in default text for the editable system prompts. Powers the
  // "Restore default" button on prompt editors: a cleared prompt persists "" and the backend
  // pydantic default only fills ABSENT keys, so the default text is otherwise unrecoverable here.
  prompt_defaults: Record<string, string>;
};

export type PreferencesPatchPayload = PreferencesPayload & {
  changed: string[];
};

export async function getPreferences(): Promise<PreferencesPayload> {
  return apiRequest<PreferencesPayload>('/preferences');
}

export async function patchPreferences(
  edits: Record<string, unknown>
): Promise<PreferencesPatchPayload> {
  return apiRequest<PreferencesPatchPayload>('/preferences', {
    method: 'PATCH',
    body: { edits }
  });
}

/** One of Hiro's tools (the backend's `HiroToolView`), for its switch in Settings and the chat window's "Tools off" box. */
export type HiroTool = {
  name: string;
  label: string;
  help: string;
  /** `always`: used with agent tools on or off; `with_tools`: only while the main tools switch is on. */
  available: 'always' | 'with_tools';
  /** Part of how Hiro works: always on, with no switch. */
  built_in: boolean;
  /** Not switched off in the saved settings (`chat.tools_off`); for a tool that follows a feature, the feature is on. */
  on: boolean;
  /** The feature whose switch it follows (Settings → Features); "" when it has its own switch. */
  follows: string;
};

export async function getHiroTools(): Promise<HiroTool[]> {
  return apiRequest<HiroTool[]>('/preferences/hiro-tools');
}

/** One of Hiro's skills (the backend's `HiroSkillView`), for its switch in Settings and its text to read. */
export type HiroSkill = {
  id: string;
  name: string;
  /** When it applies: its line in the list of skills Hiro has. */
  when: string;
  text: string;
  /** Not switched off in the saved settings (`chat.skills_off`). */
  on: boolean;
};

export async function getHiroSkills(): Promise<HiroSkill[]> {
  return apiRequest<HiroSkill[]>('/preferences/hiro-skills');
}

/** What the voice hints are picked from (the backend's `VoiceHintChoices`): the names include the ones taken out. */
export type VoiceHintChoices = { names: string[] };

export const getVoiceHintChoices = (signal?: AbortSignal) =>
  apiRequest<VoiceHintChoices>('/preferences/voice-hints', { signal });

/** Every language a transcription profile can expect (the backend's `SpeechLanguage`). */
export type SpeechLanguage = { code: string; name: string };

export const getSpeechLanguages = (signal?: AbortSignal) =>
  apiRequest<SpeechLanguage[]>('/preferences/speech-languages', { signal });

/** The hints as the page holds them, saved or not, with the picked transcription profile's model and languages. */
export type VoiceHintsDraft = {
  model: string | null;
  languages: string[];
  names_off: string[];
  words: string[];
  free_text: string;
};

/** What that model gets beside the audio (the backend's `VoiceHintsSent`); `model` is its name, "" = none is picked. */
export type VoiceHintsSent = {
  model: string;
  fields: { name: string; value: string[] | string }[];
  /** What this model can't take, in words. */
  not_sent: string[];
};

/** Asks what would be sent; it sends and saves nothing. */
export const getVoiceHintsSent = (draft: VoiceHintsDraft, signal?: AbortSignal) =>
  apiRequest<VoiceHintsSent>('/preferences/voice-hints/sent', { method: 'POST', body: draft, signal });

/** The tools that stay on when agent tools are off: available always, and not switched off in Settings. */
export function alwaysOnLabels(tools: readonly HiroTool[]): string[] {
  return tools.filter((t) => t.available === 'always' && t.on).map((t) => t.label);
}
