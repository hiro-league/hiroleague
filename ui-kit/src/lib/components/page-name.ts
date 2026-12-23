// The open page's name, as the side menu names it, and what the browser's tab says: "<page> - <app>". One place, read by
// the shell for every page (app-head.svelte draws it): a page with a <title> of its own would leave that title standing
// on the next page that has none. Pure, with tests (page-name.test.ts).
import type { Me } from '$hiro-app/api';
import { APP } from '$hiro-app/app';
import { MENU_PAGES } from '$hiro-app/menu';
import { inBuild, pageAllowed, trimSlash, under } from '$kit/state/pages';
import { otherPages } from './app-facts';
import type { WhoState } from '$kit/state/who.svelte';
import type { MenuPage } from './menu';

/** The name of the page with this route id, or of the menu's page it is under; null for an address that leads nowhere. */
export function pageName(routeId: string | null): string | null {
	if (routeId === null) return null;
	const other = Object.entries(otherPages()).find(([route]) => trimSlash(route) === trimSlash(routeId));
	return other?.[1] ?? (Object.values(MENU_PAGES) as MenuPage[]).find((p) => under(p.route, routeId))?.title ?? null;
}

/** What a page that couldn't open is called. */
export const errorName = (status: number) => (status === 404 ? 'Page not found' : "Page couldn't open");

interface Shown {
	routeId: string | null;
	/** Who is asking, as the shell knows it (state/who). */
	state: WhoState;
	me: Me | null;
	/** The HTTP status, when the page couldn't open. */
	failed?: number;
	/** The app's own name for what is open, when the menu's isn't it (one project's report). */
	own?: string;
	/** A page shown alone (`openRoutes`): nobody is asked who they are. */
	alone?: boolean;
}

/** The name of what the shell shows: the page, or what stands in its place. */
export function shownName({ routeId, state, me, failed, own, alone }: Shown): string | null {
	if (!alone) {
		if (state === 'signin') return 'Sign in';
		if (state === 'blocked') return 'No access';
	}
	if (failed) return errorName(failed);
	if (own) return own;
	if (!alone && state === 'ok' && !pageAllowed(me, routeId)) return inBuild(routeId) ? 'No access' : 'Not available';
	return pageName(routeId);
}

/** What the browser's tab says. */
export const tabTitle = (name: string | null) => (name ? `${name} - ${APP.name}` : APP.name);
