// The app switcher's list: the apps the person using this app may open. Every Hiro backend answers it at /api/apps:
// the HiroLeague core (its dashboard's Apps card reads the same) and each app on the backend kit (hiro_extension_kit
// hiroleague_api.py, which asks the core: sites.list).
import { api, apiUrl } from './client';

/** One app: the core's Apps card entry. */
export type AppTile = {
	/** Its name in the core ("net"); "hiroleague" for the core itself. */
	extension: string;
	title: string;
	/** The line icon's name the app declared; no page draws it (an app with no picture has the "Unknown" one). */
	icon: string;
	/** The app's own large picture, which it ships in its build and the core keeps: its address, ready for an <img>; ''
	 * or missing: it has none, and components/app-picture.svelte draws the "Unknown" one. */
	picture?: string;
	url: string;
	/** Connected to HiroLeague right now (an app the owner switched off isn't in the list at all). */
	online: boolean;
	/** The app this list is shown in. */
	here: boolean;
	/** On the core's own tile: its Extensions page's address, for someone who may open that page; '' or missing on the
	 * others, and from a core that doesn't say it. */
	extensions_url?: string;
};

// A backend names a picture under its own /api/ ("apps/net/picture?v=…"), whatever prefix the app is opened at.
export const listApps = async (): Promise<AppTile[]> =>
	(await api<{ apps: AppTile[] }>('apps')).apps.map((a) => ({ ...a, picture: a.picture ? apiUrl(a.picture) : '' }));
