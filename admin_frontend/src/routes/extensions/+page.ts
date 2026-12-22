import { redirect } from '@sveltejs/kit';
import { approvalAddress } from '$lib/features/extensions/shared/approval-address';
import type { PageLoad } from './$types';

/** The link the apps' Settings → HiroLeague pages have (`?show=approval`) opens the Needs approval tab. */
export const load: PageLoad = ({ url }) => {
  const to = approvalAddress(url);
  if (to) redirect(307, to);
};
