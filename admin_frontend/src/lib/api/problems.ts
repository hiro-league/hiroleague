import { apiRequest } from './client';

/** Something wrong now (the route's `Problem`, runtime/problems.py). */
export type Problem = {
  id: string;
  /** What is wrong, in a few words. */
  title: string;
  /** Why, and what helps; '' when there is nothing to add. */
  fix: string;
  since: string | null;
  /** Who noticed: the core or an app, by the name people read. */
  source: string;
  tone: 'error' | 'warn';
  /** The page it is dealt with on: the admin's, or the app's own when `app` is set. */
  path: string;
  /** The app's name in the core, '' for a page of the admin. */
  app: string;
};

/** What stops Hiro for everyone: the bar above every page. */
export const listCritical = async (signal?: AbortSignal) =>
  (await apiRequest<{ problems: Problem[] }>('/problems/critical', { signal })).problems;

/** What can wait: the dashboard's Needs attention card. */
export const listAttention = async (signal?: AbortSignal) =>
  (await apiRequest<{ problems: Problem[] }>('/problems', { signal })).problems;
