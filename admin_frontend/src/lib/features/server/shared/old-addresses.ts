// The addresses that pages of their own had before they became tabs of Server & Extensions. Pure, with tests.

/** Where an `/extensions` address goes: the Extensions tab, the rest of the address kept. Links to it stay in use: the
 * app switcher and the Settings pages of the apps, the core's own problems, jobs and setup items. The apps that wait for
 * the owner are `?show=approval`; `?tab=approval` named them too. */
export function extensionsAddress(url: URL): string {
  const to = new URL(url);
  to.pathname = to.pathname.replace(/\/extensions\/?$/, '/server');
  if (to.searchParams.get('tab') === 'approval') to.searchParams.set('show', 'approval');
  to.searchParams.set('tab', 'extensions');
  return `${to.pathname}${to.search}${to.hash}`;
}

/** Where `/server?tab=setup` goes: the first tab, whose Install steps button opens what it showed. Null for any other
 * address. */
export function setupAddress(url: URL): string | null {
  if (url.searchParams.get('tab') !== 'setup') return null;
  const to = new URL(url);
  to.searchParams.set('tab', 'workspaces');
  return `${to.pathname}${to.search}${to.hash}`;
}
