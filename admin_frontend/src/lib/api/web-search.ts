import { apiRequest } from './client';

/** The owner's own web search key (the core's routes/web_search.py): whether there is one, never the key itself. */
export type WebSearchKey = { kept: boolean };

export const getWebSearchKey = (signal?: AbortSignal) => apiRequest<WebSearchKey>('/web-search', { signal });

export const saveWebSearchKey = (apiKey: string) =>
  apiRequest<WebSearchKey>('/web-search', { method: 'POST', body: { api_key: apiKey } });

export const removeWebSearchKey = () => apiRequest<WebSearchKey>('/web-search', { method: 'DELETE' });
