// What the kit reads of the app's own facts ($hiro-app/app) that an app may leave out, with what stands in for it.
import { APP } from '$hiro-app/app';
import unknown from './unknown-app.webp';

interface AppFacts {
	/** The app's one small image, a picture file's address: in the browser's tab, beside its name in the menu and on the
	 * sign-in page. Left out: it has none yet, and the kit's "Unknown" picture stands in. */
	image?: string;
	/** The names of its pages that aren't in the menu (a sign-in page, a TV screen), by route. */
	otherPages?: Record<string, string>;
}
// Asked for, not read as this file loads: an app's app.ts may import a kit component that comes back here, and APP isn't
// there yet then (the whole page stays blank).
const facts = (): AppFacts & { name: string } => APP;

export const appImage = () => facts().image ?? unknown;
export const otherPages = () => facts().otherPages ?? {};
