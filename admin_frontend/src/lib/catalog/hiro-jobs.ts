/**
 * Hiro's own AI jobs (Phase 7b step 5): each job (chat, memory retrieval, knowledge answering, …)
 * points at ONE AI profile (`prefs.ai.profiles`) through its own preference field; an unset field of a
 * background job uses the default profile (`llm.background_profile`) whole; chat, reading pictures and
 * the default profile itself have nothing when unset, i.e. off.
 *
 * Mirrors the backend's `domain/preferences/jobs.JOB_PRESETS` (id, field, label, when_empty) so
 * pages that only hold preferences (Settings) can say what a job uses on the DRAFT.
 * `GET /api/ai/profiles` returns the same table as `jobs` (plus the model each runs with now); the
 * `hiro-jobs` test asserts the paths here are exactly the schema's `ai_profile_ref` fields. Pure.
 */
import type { AiProfile, VoiceProfile } from '$lib/api/generated/preferences.generated';
import type { PreferencePath } from '$lib/api/generated/preferences-paths.generated';
import type { JobWhenEmpty } from '$lib/api/ai';

export type HiroJobId =
  | 'chat'
  | 'background'
  | 'memory'
  | 'knowledge'
  | 'rewrite'
  | 'graph_extraction'
  | 'graph_small'
  | 'vision'
  | 'reminders'
  | 'memory_extraction'
  | 'initiation';

export type HiroJob = {
  id: HiroJobId;
  /** The preference field holding the job's AI profile id (null = not set). */
  path: PreferencePath;
  label: string;
  /** What an unset field means: the default profile, or nothing (the job is off). */
  whenEmpty: JobWhenEmpty;
};

export const HIRO_JOBS: readonly HiroJob[] = [
  { id: 'chat', path: 'llm.chat_profile', label: "Hiro's chat", whenEmpty: 'off' },
  { id: 'background', path: 'llm.background_profile', label: 'Default profile', whenEmpty: 'off' },
  { id: 'memory', path: 'memory.retrieval.profile', label: 'Memory retrieval', whenEmpty: 'background' },
  { id: 'knowledge', path: 'knowledge.answering.profile', label: 'Knowledge answering', whenEmpty: 'background' },
  {
    id: 'rewrite',
    path: 'knowledge.answering.rewrite_profile',
    label: 'Knowledge query rewrite',
    whenEmpty: 'background'
  },
  { id: 'graph_extraction', path: 'graph.extraction_profile', label: 'Graph extraction', whenEmpty: 'background' },
  { id: 'graph_small', path: 'graph.small_profile', label: 'Graph small steps', whenEmpty: 'background' },
  { id: 'vision', path: 'llm.vision_profile', label: 'Reading pictures', whenEmpty: 'off' },
  { id: 'reminders', path: 'reminders.agent_profile', label: 'Reminder agent', whenEmpty: 'background' },
  { id: 'memory_extraction', path: 'memory.person.profile', label: 'Memory extraction', whenEmpty: 'background' },
  { id: 'initiation', path: 'initiation.profile', label: 'Initiation turn', whenEmpty: 'background' }
];

/** Hiro's own voice: the voice profile its voice replies use after the character's own. */
export const HIRO_VOICE_PATH: PreferencePath = 'voice.hiro_profile';

/** The plan-tool providers (Claude Code, Codex): a job may not point at their models. */
export const AI_PLAN_PROVIDERS: readonly string[] = ['claude_code', 'codex'];

export function isPlanModel(model: string | null | undefined): boolean {
  return AI_PLAN_PROVIDERS.includes((model ?? '').split(':')[0]);
}

export function hiroJob(id: HiroJobId): HiroJob {
  const job = HIRO_JOBS.find((j) => j.id === id);
  if (!job) throw new Error(`Unknown Hiro job ${id}`);
  return job;
}

export function hiroJobByPath(path: string): HiroJob | undefined {
  return HIRO_JOBS.find((j) => j.path === path);
}

/** Just the bits of preferences these helpers read (the draft or a saved payload). */
type PrefsWithProfiles = { ai: { profiles: Record<string, AiProfile> } };

function readPath(prefs: unknown, path: string): unknown {
  let node: unknown = prefs;
  for (const part of path.split('.')) {
    if (node === null || typeof node !== 'object') return undefined;
    node = (node as Record<string, unknown>)[part];
  }
  return node;
}

/** The AI profile id the job's own field holds (null when not set). */
export function jobProfileRef(prefs: unknown, id: HiroJobId): string | null {
  const value = readPath(prefs, hiroJob(id).path);
  return typeof value === 'string' && value.trim() ? value.trim() : null;
}

export type ResolvedJobProfile = {
  /** The field that supplied the profile: the job's own, or the default profile's. */
  from: HiroJob;
  profileId: string;
  /** Absent when the field names a profile that doesn't exist. */
  profile: AiProfile | undefined;
};

/** The profile a job runs with: its own field's, else the default profile's when its unset field means it. */
export function resolveJobProfile(prefs: PrefsWithProfiles, id: HiroJobId): ResolvedJobProfile | null {
  const from = jobProfileRef(prefs, id) ? hiroJob(id) : hiroJob(id).whenEmpty === 'background' ? hiroJob('background') : null;
  const ref = from && jobProfileRef(prefs, from.id);
  return from && ref ? { from, profileId: ref, profile: prefs.ai.profiles?.[ref] } : null;
}

/** Jobs whose own field points straight at the profile ("Hiro's chat, Memory retrieval"). */
export function jobsUsingProfile(prefs: unknown, profileId: string): HiroJob[] {
  return HIRO_JOBS.filter((j) => jobProfileRef(prefs, j.id) === profileId);
}

/** How a model is named on a line: catalog display name and provider label when known. */
export type ModelNamer = (model: string) => { provider: string; model: string };

/** The plain id split ("google:gemini-x" → "google", "gemini-x"); the fallback namer. */
export const rawModelNamer: ModelNamer = (model) => {
  const i = model.indexOf(':');
  return i > 0 ? { provider: model.slice(0, i), model: model.slice(i + 1) } : { provider: '', model };
};

/** "Google · Gemini 3.8 Flash · temperature 0.3 · 2,048 tokens · thinking low". */
export function aiProfileLine(profile: AiProfile, namer: ModelNamer = rawModelNamer): string {
  const { provider, model } = namer(profile.model);
  const parts = [provider, model].filter(Boolean);
  if (profile.temperature != null) parts.push(`temperature ${profile.temperature}`);
  if (profile.max_tokens != null) parts.push(`${profile.max_tokens.toLocaleString('en-US')} tokens`);
  parts.push(profile.thinking ? `thinking ${profile.thinking}` : 'thinking: model default');
  return parts.join(' · ');
}

/** "Google · Gemini 3.8 Flash TTS · Kore". */
export function voiceProfileLine(profile: VoiceProfile, namer: ModelNamer = rawModelNamer): string {
  const { provider, model } = namer(profile.model);
  const parts = [provider, model, profile.voice_label || profile.voice].filter(Boolean);
  return parts.join(' · ');
}

/** What an unset field means when it is off, in words. */
export function jobOffLine(id: HiroJobId): string {
  if (id === 'vision') return "Not set: pictures aren't read.";
  if (id === 'background') return 'Not set: background jobs with no profile of their own are off.';
  return 'Not set: off.';
}

/**
 * What an unset job field means, in words: "Not set: uses the default profile — Default profile: gemini-flash." or
 * "Not set: off." — computed on the given preferences (the draft on Settings).
 */
export function jobFallbackLine(prefs: PrefsWithProfiles, id: HiroJobId, namer: ModelNamer = rawModelNamer): string {
  if (hiroJob(id).whenEmpty === 'off') return jobOffLine(id);
  const resolved = resolveJobProfile(prefs, id);
  if (!resolved) return "Not set: uses the default profile, which isn't set either (off).";
  const name = resolved.profile?.label ?? resolved.profileId;
  const line = resolved.profile ? `: ${namer(resolved.profile.model).model}` : '';
  return `Not set: uses the default profile — ${name}${line}.`;
}

/** Profiles by name, in order; an id with no profile stands as it is. */
export const profileNames = (ids: readonly string[], known: readonly { id: string; name: string | null }[]): string =>
  ids.map((id) => known.find((p) => p.id === id)?.name || id).join(', ');
