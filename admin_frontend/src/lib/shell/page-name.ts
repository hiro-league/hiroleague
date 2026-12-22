// The open page's name, as the side menu names it, for the top bar. Pure, with tests (page-name.test.ts).
import { APP } from '$lib/app/app';
import { under } from '$kit/state/pages';
import { navItems } from './nav';

/** The name of the page with this route id (or the one it is under); the app's own name for a page not in the menu's
 * list (an address that leads nowhere). */
export const pageName = (routeId: string | null): string => navItems.find((item) => under(item.path, routeId))?.label ?? APP.name;
