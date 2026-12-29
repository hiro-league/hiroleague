/** A message's words as the blocks a bubble draws: paragraphs and lists, each with the direction it reads in. Hiro's
 * words are markdown (bold, lists); a person's are shown as typed. Nothing here is HTML: the bubble draws each piece as
 * text. Pure, tested in message-blocks.test.ts. */
import { Marked, type Token, type Tokens } from 'marked';
import { messageParts } from './message-links';
import { itemDirection, textDirection, type Direction } from './text-direction';

export type Inline =
  | { kind: 'text'; text: string; href?: string }
  | { kind: 'code'; text: string }
  | { kind: 'break' }
  | { kind: 'strong' | 'em' | 'del'; children: Inline[] }
  | { kind: 'link'; href: string; children: Inline[] };

export type Line = { dir: Direction; inline: Inline[] };
export type ListItem = { dir: Direction; blocks: Block[] };
export type Block =
  | { kind: 'text'; heading: boolean; lines: Line[] }
  | { kind: 'list'; ordered: boolean; start: number; dir: Direction; items: ListItem[] }
  | { kind: 'quote'; dir: Direction; blocks: Block[] }
  | { kind: 'code'; text: string }
  | { kind: 'rule' };

const parser = new Marked({
  gfm: true,
  breaks: true,
  tokenizer: {
    // Links are found by messageParts, which knows where one ends in Arabic too ("https://a.b،")
    url: () => undefined,
    // Words set in by four spaces are words, not code
    code: () => undefined
  }
});

const linked = (text: string): Inline[] => messageParts(text).map((p) => ({ kind: 'text', ...p }));

function inlineOf(tokens: readonly Token[]): Inline[] {
  return tokens.flatMap((token): Inline[] => {
    const t = token as Tokens.Generic;
    switch (t.type) {
      case 'strong':
      case 'em':
      case 'del':
        return [{ kind: t.type, children: inlineOf(t.tokens ?? []) }];
      case 'codespan':
        return [{ kind: 'code', text: t.text }];
      case 'br':
        return [{ kind: 'break' }];
      case 'link':
        // Only an address a browser opens safely; anything else stays as it was written
        return /^(https?:|mailto:)/i.test(t.href)
          ? [{ kind: 'link', href: t.href, children: inlineOf(t.tokens ?? []) }]
          : linked(t.raw);
      case 'escape':
        return [{ kind: 'text', text: t.text }];
      case 'checkbox':
        return [{ kind: 'text', text: t.checked ? '☑ ' : '☐ ' }];
      case 'text':
        return t.tokens ? inlineOf(t.tokens) : linked(t.text);
      default:
        return linked(t.raw);
    }
  });
}

function wordsOf(inline: readonly Inline[]): string {
  return inline
    .map((i) => ('children' in i ? wordsOf(i.children) : i.kind === 'break' ? ' ' : 'href' in i && i.href ? ' ' : i.text))
    .join('');
}

/** One line for each line break, since each may read in its own direction. */
function linesOf(inline: Inline[], direction: (words: string) => Direction): Line[] {
  const lines: Inline[][] = [[]];
  for (const i of inline) {
    if (i.kind === 'break') lines.push([]);
    else lines.at(-1)!.push(i);
  }
  return lines.filter((l) => l.length).map((l) => ({ dir: direction(wordsOf(l)), inline: l }));
}

function blocksOf(tokens: readonly Token[], fallback: Direction, direction = byWords(fallback)): Block[] {
  return tokens.flatMap((token): Block[] => {
    const t = token as Tokens.Generic;
    switch (t.type) {
      case 'space':
        return [];
      case 'hr':
        return [{ kind: 'rule' }];
      case 'code':
        return [{ kind: 'code', text: t.text }];
      case 'blockquote': {
        const dir = direction(t.text);
        return [{ kind: 'quote', dir, blocks: blocksOf(t.tokens ?? [], dir) }];
      }
      case 'list': {
        const list = token as Tokens.List;
        const dir = direction(list.items.map((i) => i.text).join('\n'));
        return [
          {
            kind: 'list',
            ordered: list.ordered,
            start: Number(list.start) || 1,
            dir,
            items: list.items.map((i) => ({
              dir: itemDirection(i.text, dir),
              blocks: blocksOf(i.tokens, dir, (words) => itemDirection(words, dir))
            }))
          }
        ];
      }
      case 'heading':
      case 'paragraph':
      case 'text': {
        const lines = linesOf(inlineOf(t.tokens ?? [token]), direction);
        return lines.length ? [{ kind: 'text', heading: t.type === 'heading', lines }] : [];
      }
      default:
        // What a chat has no drawing for (a table, HTML) stays as it was written
        return asTyped(t.raw, fallback);
    }
  });
}

const byWords = (fallback: Direction) => (words: string) => textDirection(words) ?? fallback;

/** The words as typed: a block for each stretch between empty lines. */
function asTyped(text: string, fallback: Direction): Block[] {
  return text
    .split(/\n[^\S\n]*(?:\n[^\S\n]*)+/)
    .map((part) => part.split('\n').filter((l) => l.trim()))
    .filter((lines) => lines.length)
    .map((lines) => ({
      kind: 'text',
      heading: false,
      lines: lines.map((l) => ({ dir: byWords(fallback)(l), inline: linked(l) }))
    }));
}

/** `markdown`: Hiro's own words; a person's are never read as marks. */
export function messageBlocks(text: string, markdown: boolean): Block[] {
  const fallback = textDirection(text) ?? 'ltr';
  return markdown ? blocksOf(parser.lexer(text), fallback) : asTyped(text, fallback);
}
