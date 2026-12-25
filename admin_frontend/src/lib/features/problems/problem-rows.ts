import type { AppTile } from '$kit/api/apps';
import { dateTime } from '$kit/format/time';
import type { Problem } from '$lib/api/problems';

/** The most rows the card shows before "N more": it stays a summary. */
const FIRST = 5;

/** The rows shown at first. One row over the limit is shown rather than hidden behind "1 more". */
export function shownFirst(rows: Problem[]): Problem[] {
  return rows.length <= FIRST + 1 ? rows : rows.slice(0, FIRST);
}

/** The line under a problem: who noticed, since when, why. */
export function problemLine(problem: Problem, now?: number): string {
  const since = problem.since ? `since ${dateTime(problem.since, { now })}` : '';
  return [problem.source, since, problem.fix].filter(Boolean).join(' · ');
}

/** The line under a warning's title on a chat page: since when, why and what helps. */
export function warningLine(problem: Problem, now?: number): string {
  const since = problem.since ? `Since ${dateTime(problem.since, { now })}.` : '';
  return [since, problem.fix].filter(Boolean).join(' ');
}

/** Where a problem is dealt with: a page of the admin, or the app's own page on its site (undefined while its address
 * isn't known). */
export function hrefOf(problem: Problem, apps: Pick<AppTile, 'extension' | 'url'>[], base: string): string | undefined {
  if (!problem.app) return `${base}${problem.path}`;
  const site = apps.find((a) => a.extension === problem.app)?.url;
  return site ? `${site.replace(/\/$/, '')}${problem.path}` : undefined;
}
