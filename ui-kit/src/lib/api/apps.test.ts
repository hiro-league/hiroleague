// The app switcher's list, as every Hiro backend answers it: a picture's address is made ready for an <img>.
import { afterEach, expect, it, vi } from 'vitest';

vi.mock('$app/paths', () => ({ resolve: () => '/prefix/' }));
vi.mock('$hiro-app/app', () => ({ APP: { name: 'TestHiro', api: {} } }));

const { listApps } = await import('./apps');

afterEach(() => vi.unstubAllGlobals());

it("gives an app's picture its address under this app's own, and '' to one with none", async () => {
	const apps = [{ extension: 'net', picture: 'apps/net/picture?v=abc' }, { extension: 'eval', picture: '' }, { extension: 'old' }];
	vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve({ apps }) }));
	expect((await listApps()).map((a) => a.picture)).toEqual(['/prefix/api/apps/net/picture?v=abc', '', '']);
});
