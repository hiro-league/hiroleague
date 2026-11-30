// What a piece says of its own version, for the menu footer's line and the About sheet (version-line.svelte,
// about-sheet.svelte). An app's comes from its health answer (GET /api/health: the backend kit's version answer,
// hiro_extension_kit/version.py); the core's admin hands the core's own to the shell, with no `built_with` (it is the
// release the apps are built with). The backend works out behind and the core an app needs; the page shows them.
// The version format is the Versioning design's: a release is "0.3.14+b87" (the build after +b), a dev build
// "0.3.15.dev4+g1a2b3c4d5.dirty" (the next patch, then the commits since the last tag, the commit, and .dirty with
// uncommitted edits).

import type { Environment } from './environment';

/** A Hiro League release, the one an app is built with or the core it runs on. */
export type CoreRelease = { version: string; build: number | null };

export type PieceVersion = {
	/** The version as carried: "0.1.7+b12", or a dev build's "0.1.8.dev3+g1a2b3c4.dirty". */
	version: string;
	/** Its build, null for a dev build. */
	build: number | null;
	/** A dev build: an env's, not a release. */
	dev: boolean;
	/** A dev build with uncommitted edits. */
	edited: boolean;
	/** The Hiro League release whose kits and SDK the app is built with; null for the core itself. */
	built_with: string | null;
	/** The kits changed after the release the app is built with; null when it isn't known (the core's own, or no
	 * release says where the kits last changed yet). */
	behind: boolean | null;
	/** The release it needs when it is built with a newer Hiro League than the core it runs on, else null. */
	needs_core: string | null;
	/** The core this app talks to; null for the core itself, or while the app can't reach it. */
	core: CoreRelease | null;
	/** The core's own answer only: the release in which the kits last changed (null until a release says it). */
	kits?: string | null;
};

/** The three numbers of a version, "0.3.15" of "0.3.15.dev4+g1a2b3c4.dirty" or of "0.3.14+b87". */
export function numbersOf(version: string): string {
	return version.match(/^\d+\.\d+\.\d+/)?.[0] ?? version;
}

/** A release's words: "0.3.14 · build 87", or "0.3.14" when its build isn't known. */
export function releaseWords(r: CoreRelease): string {
	return r.build === null ? numbersOf(r.version) : `${numbersOf(r.version)} · build ${r.build}`;
}

/** The menu footer's line, after the piece's name: "0.1.7 · build 12" for a release; "0.1.8 dev · E2 · edited" for
 * a dev build, with its environment when the address tells it. */
export function versionLine(v: PieceVersion, env: Environment | null): string {
	if (!v.dev) return releaseWords(v);
	const parts = [`${numbersOf(v.version)} dev`];
	if (env?.kind === 'dev') parts.push(`E${env.n}`);
	if (v.edited) parts.push('edited');
	return parts.join(' · ');
}
