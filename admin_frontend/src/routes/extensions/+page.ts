import { redirect } from '@sveltejs/kit';
import { extensionsAddress } from '$lib/features/server/shared/old-addresses';
import type { PageLoad } from './$types';

/** Extensions is a tab of Server & Extensions; this address stays, for the links that use it. */
export const load: PageLoad = ({ url }) => redirect(307, extensionsAddress(url));
