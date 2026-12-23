import { describe, expect, it } from 'vitest';
import type { Me } from '$hiro-app/api';
import { APP } from '$hiro-app/app';
import { MENU_PAGES } from '$hiro-app/menu';
import { PAGES } from '$hiro-app/pages';
import type { MenuPage } from './menu';
import { pageName, shownName, tabTitle } from './page-name';

const pages = Object.values(MENU_PAGES) as MenuPage[];
const owner = { owner: true, state: 'ok', access: {} } as unknown as Me;
const nobody = { owner: false, state: 'ok', access: {} } as unknown as Me;
const ok = { state: 'ok', me: owner } as const;

describe('pageName', () => {
	it('names every page as the menu does, with or without a slash at the end', () => {
		for (const p of pages) {
			expect(pageName(p.route)).toBe(p.title);
			expect(pageName(`${p.route}/`.replace('//', '/'))).toBe(p.title);
		}
	});

	it('gives nothing to an address that leads nowhere', () => {
		expect(pageName(null)).toBeNull();
		expect(pageName('/no-such-page')).toBeNull();
	});
});

describe('shownName', () => {
	const home = pages.find((p) => p.route === '/')!;

	it('is the page, or the app\'s own name for what is open in it', () => {
		expect(shownName({ routeId: '/', ...ok })).toBe(home.title);
		expect(shownName({ routeId: '/', ...ok, own: 'One project' })).toBe('One project');
	});

	it('says what stands in the page\'s place', () => {
		expect(shownName({ routeId: '/', state: 'signin', me: null, own: 'One project' })).toBe('Sign in');
		expect(shownName({ routeId: '/', state: 'blocked', me: nobody })).toBe('No access');
		expect(shownName({ routeId: null, ...ok, failed: 404 })).toBe('Page not found');
		expect(shownName({ routeId: '/', ...ok, failed: 500 })).toBe("Page couldn't open");
		const guarded = PAGES.find((p) => p.any.length > 0)!;
		expect(shownName({ routeId: guarded.route, state: 'ok', me: nobody })).toBe('No access');
	});

	it('keeps the page\'s name while nobody is known, and on a page shown alone', () => {
		expect(shownName({ routeId: '/', state: 'loading', me: null })).toBe(home.title);
		expect(shownName({ routeId: '/', state: 'signin', me: null, alone: true })).toBe(home.title);
	});
});

describe('tabTitle', () => {
	it('is the page, a dash, the app; the app alone when nothing names the page', () => {
		expect(tabTitle('Settings')).toBe(`Settings - ${APP.name}`);
		expect(tabTitle(null)).toBe(APP.name);
	});
});
