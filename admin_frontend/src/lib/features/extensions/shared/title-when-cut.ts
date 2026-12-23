import type { Attachment } from 'svelte/attachments';

/** The whole text as a tooltip, only while the element cuts it (a `line-clamp-*`), whatever its width becomes. */
export const titleWhenCut =
  (text: string): Attachment<HTMLElement> =>
  (el) => {
    const set = () => (el.scrollHeight > el.clientHeight ? el.setAttribute('title', text) : el.removeAttribute('title'));
    const watch = new ResizeObserver(set);
    watch.observe(el);
    return () => watch.disconnect();
  };
