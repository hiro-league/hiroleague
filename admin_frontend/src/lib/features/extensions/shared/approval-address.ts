/** Where `/extensions?show=approval` goes: the same address with the tab named the way every page names it
 * (`?tab=approval`). Null for any other address. */
export function approvalAddress(url: URL): string | null {
  if (url.searchParams.get('show') !== 'approval') return null;
  const to = new URL(url);
  to.searchParams.delete('show');
  to.searchParams.set('tab', 'approval');
  return `${to.pathname}${to.search}${to.hash}`;
}
