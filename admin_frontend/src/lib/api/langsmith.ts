import { apiRequest } from './client';

/** Hiro's AI traces to the owner's own LangSmith account (the core's routes/langsmith.py): whether they are sent and
 * whether there is a key, never the key itself. */
export type LangSmith = { on: boolean; kept: boolean };

export const getLangSmith = (signal?: AbortSignal) => apiRequest<LangSmith>('/langsmith', { signal });

export const switchLangSmith = (on: boolean) => apiRequest<LangSmith>('/langsmith', { method: 'POST', body: { on } });

/** Saved once LangSmith has accepted it. */
export const saveLangSmithKey = (apiKey: string) =>
  apiRequest<LangSmith>('/langsmith/key', { method: 'POST', body: { api_key: apiKey } });

export const removeLangSmithKey = () => apiRequest<LangSmith>('/langsmith/key', { method: 'DELETE' });
