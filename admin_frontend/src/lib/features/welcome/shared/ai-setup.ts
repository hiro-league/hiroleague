// What Hiro uses AI for at the first open (the welcome wizard's models screen): each job, how much it is needed, what it
// gives. The model picked for each comes from the core (services/setup/models.py, the core's own rule: the first
// provider kept that recommends a model for a job gets it). Pure, tested next to it.
import type { CatalogModelRow } from '$lib/api/catalog';

export type JobKey = 'chat' | 'memory' | 'listen';
export type JobLevel = 'needed' | 'recommended' | 'optional';

export interface Job {
  key: JobKey;
  /** The catalog's kind of model for it. */
  kind: 'chat' | 'embedding' | 'stt';
  label: string;
  /** How much the person needs it. */
  level: JobLevel;
  /** What they get from it, and what they go on without. */
  hint: string;
  /** What its box says while no model is picked. */
  empty: string;
}

/** In the order shown: needed, recommended, optional. */
export const JOBS: Job[] = [
  { key: 'chat', kind: 'chat', label: 'Hiro chats with', level: 'needed', hint: 'Hiro answers you with this model.', empty: 'No model picked yet.' },
  {
    key: 'memory',
    kind: 'embedding',
    label: 'Hiro remembers with',
    level: 'recommended',
    hint: 'Hiro remembers what you tell it between chats. Without it, every chat starts fresh.',
    empty: 'Off for now: every chat starts fresh.'
  },
  {
    key: 'listen',
    kind: 'stt',
    label: 'Hiro listens with',
    level: 'optional',
    hint: 'Hiro understands voice messages. Without it, you type to Hiro.',
    empty: 'Off for now: you type to Hiro.'
  }
];

export const LEVEL_WORD: Record<JobLevel, string> = { needed: 'Required', recommended: 'Recommended', optional: 'Optional' };

export type Picks = Record<JobKey, string | null>;

/** The catalog's models that do a job: of its kind, or also valid for it (a chat model that transcribes). */
export function modelsFor(job: Job, models: CatalogModelRow[]): CatalogModelRow[] {
  return models.filter((m) => m.model_kind === job.kind || (m.extra_kinds ?? []).includes(job.kind));
}

/** The provider of a picked model ('' = none picked, or a model the catalog doesn't know). */
export function providerOf(modelId: string | null, models: CatalogModelRow[]): string {
  return models.find((m) => m.id === modelId)?.provider_id ?? '';
}

/** Whether the models can be saved: every needed job has a model, and every picked model's provider is in use. */
export function picksReady(picks: Picks, inUse: string[], models: CatalogModelRow[]): boolean {
  return JOBS.every((job) => {
    const picked = picks[job.key];
    if (!picked) return job.level !== 'needed';
    return inUse.includes(providerOf(picked, models));
  });
}
