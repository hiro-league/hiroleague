import { base } from '$app/paths';
import { redirect } from '@sveltejs/kit';
import { preferenceTabHref } from '$lib/features/preferences/shared/preferences-tabs';
import { isFeatureActive } from '$lib/shell/features';
import type { PageLoad } from './$types';

/** While the Characters page is hidden (the feature ledger), its addresses open where Hiro is edited. */
export const load: PageLoad = () => {
  if (!isFeatureActive('characters')) redirect(307, preferenceTabHref('hiro', base));
};
