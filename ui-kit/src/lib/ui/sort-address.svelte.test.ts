import { afterEach, describe, expect, it } from 'vitest';
import { SortState } from './sort.svelte';

/** The choice a table starts on when its page is opened at this address. */
function openedAt(search: string) {
	window.history.replaceState(null, '', `/${search}`);
	let choice: { key: string | null; direction: string } | undefined;
	$effect.root(() => {
		const s = new SortState({ allowed: ['name', 'size'] as const, initial: 'name', url: true });
		choice = { key: s.key, direction: s.direction };
	})();
	return choice;
}

describe('SortState in the address', () => {
	afterEach(() => window.history.replaceState(null, '', '/'));

	it('takes the column and the way the address names', () => {
		expect(openedAt('?sort=size&sort_dir=desc')).toEqual({ key: 'size', direction: 'desc' });
	});

	it('starts as the table does when the address names a column it no longer has', () => {
		expect(openedAt('?sort=online&sort_dir=desc')).toEqual({ key: 'name', direction: 'asc' });
	});
});
