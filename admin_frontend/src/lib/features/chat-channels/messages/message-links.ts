/** The links inside a message's words, so each can be opened with a click. Pure, tested in message-links.test.ts. */

export type MessagePart = { text: string; href?: string };

const ADDRESS = /https?:\/\/[^\s<>"]+/gi;

/** The address without what only ends the sentence around it: "see https://a.b/c)." opens https://a.b/c. */
function withoutEnding(found: string): string {
  let address = found;
  for (;;) {
    const last = address.at(-1) ?? '';
    // A closing bracket belongs to the address when it opened inside it (a Wikipedia title)
    const closesItsOwn = last === ')' && address.split('(').length >= address.split(')').length;
    if (closesItsOwn || !/[.,;:!?)\]}'*_،؛؟]/.test(last)) return address;
    address = address.slice(0, -1);
  }
}

/** The words cut at each link, in order; joined again they are the same words. */
export function messageParts(text: string): MessagePart[] {
  const parts: MessagePart[] = [];
  let from = 0;
  for (const match of text.matchAll(ADDRESS)) {
    const address = withoutEnding(match[0]);
    if (!URL.canParse(address)) continue;
    if (match.index > from) parts.push({ text: text.slice(from, match.index) });
    parts.push({ text: address, href: address });
    from = match.index + address.length;
  }
  if (from < text.length) parts.push({ text: text.slice(from) });
  return parts;
}
