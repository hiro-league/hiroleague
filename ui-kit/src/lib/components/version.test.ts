import { describe, expect, it } from 'vitest';
import { numbersOf, versionLine, type PieceVersion } from './version';

const release: PieceVersion = {
	version: '0.1.7+b12',
	build: 12,
	dev: false,
	edited: false,
	built_with: '0.3.14',
	behind: true,
	needs_core: null,
	core: { version: '0.3.15+b88', build: 88 }
};
const dev: PieceVersion = { ...release, version: '0.1.8.dev3+g1a2b3c4.dirty', build: null, dev: true, edited: true };

describe('numbersOf', () => {
	it('keeps the three numbers', () => {
		expect(numbersOf('0.3.14+b87')).toBe('0.3.14');
		expect(numbersOf('0.3.15.dev4+g1a2b3c4d5.dirty')).toBe('0.3.15');
	});
});

describe('versionLine', () => {
	it('says a release with its build', () => {
		expect(versionLine(release, { kind: 'live' })).toBe('0.1.7 · build 12');
		expect(versionLine({ ...release, build: null }, null)).toBe('0.1.7');
	});

	it('says a dev build, its environment and its edits', () => {
		expect(versionLine(dev, { kind: 'dev', n: 2 })).toBe('0.1.8 dev · E2 · edited');
		expect(versionLine({ ...dev, edited: false }, null)).toBe('0.1.8 dev');
	});
});
