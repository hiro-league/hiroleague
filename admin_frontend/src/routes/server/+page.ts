import { redirect } from '@sveltejs/kit';
import { setupAddress } from '$lib/features/server/shared/old-addresses';
import type { PageLoad } from './$types';

export const load: PageLoad = ({ url }) => {
  const to = setupAddress(url);
  if (to) redirect(307, to);
};
