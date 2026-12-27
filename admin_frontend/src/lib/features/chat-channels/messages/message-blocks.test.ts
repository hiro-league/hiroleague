import { describe, expect, it } from 'vitest';
import { messageBlocks, type Block, type Inline } from './message-blocks';

const words = (inline: Inline[]): string =>
  inline.map((i) => ('children' in i ? words(i.children) : i.kind === 'break' ? '\n' : i.text)).join('');
const lines = (b: Block) => (b.kind === 'text' ? b.lines.map((l) => [l.dir, words(l.inline)]) : []);

describe("Hiro's words", () => {
  it('gives each paragraph, list and line its direction, with no marks left', () => {
    const blocks = messageBlocks(
      'صباح الخير! عندي خطة:\n\n- **الصبح:** قهوة\n- **بالليل:** الساعة 9 الفيلم، وSunrise اختيار حلو\n\nSee you at the station.',
      true
    );
    expect(blocks.map((b) => b.kind)).toEqual(['text', 'list', 'text']);
    expect(lines(blocks[0])).toEqual([['rtl', 'صباح الخير! عندي خطة:']]);
    expect(lines(blocks[2])).toEqual([['ltr', 'See you at the station.']]);
    const list = blocks[1];
    if (list.kind !== 'list') throw new Error('no list');
    expect([list.dir, list.ordered, list.items.length]).toEqual(['rtl', false, 2]);
    expect(lines(list.items[1].blocks[0])).toEqual([['rtl', 'بالليل: الساعة 9 الفيلم، وSunrise اختيار حلو']]);
  });

  it('keeps an Arabic list right to left when its items start with English titles', () => {
    const [list] = messageBlocks('- **The Blue Kite**: فيلم هادي عن ولد وطيارة ورق\n- **Paper Moon (1999)**', true);
    if (list.kind !== 'list') throw new Error('no list');
    expect(list.dir).toBe('rtl');
    expect(list.items.map((i) => i.dir)).toEqual(['rtl', 'ltr']);
  });

  it('breaks a line where it was broken, each line its own way', () => {
    const [b] = messageBlocks('أهلاً بيك\nNice to see you', true);
    expect(lines(b)).toEqual([
      ['rtl', 'أهلاً بيك'],
      ['ltr', 'Nice to see you']
    ]);
  });

  it('ends a link before the Arabic comma, and opens only web and mail addresses', () => {
    const [b] = messageBlocks('شوف https://example.com/a، وكمان [ده](javascript:x)', true);
    if (b.kind !== 'text') throw new Error('no text');
    const hrefs = b.lines[0].inline.flatMap((i) => ('href' in i && i.href ? [i.href] : []));
    expect(hrefs).toEqual(['https://example.com/a']);
    expect(words(b.lines[0].inline)).toBe('شوف https://example.com/a، وكمان [ده](javascript:x)');
  });

  it('loses no words of what it has no drawing for', () => {
    const [b] = messageBlocks('<div>one</div>', true);
    expect(lines(b)).toEqual([['ltr', '<div>one</div>']]);
    expect(messageBlocks('    set in by four', true)[0].kind).toBe('text');
  });

  it('keeps a numbered list from its own number', () => {
    const [list] = messageBlocks('3. three\n4. four', true);
    expect(list).toMatchObject({ kind: 'list', ordered: true, start: 3, dir: 'ltr' });
  });
});

describe("a person's words", () => {
  it('are shown as typed, marks and all', () => {
    const blocks = messageBlocks('- not **a list**\n# nor a title\n\n1. 😄', false);
    expect(blocks.flatMap(lines)).toEqual([
      ['ltr', '- not **a list**'],
      ['ltr', '# nor a title'],
      ['ltr', '1. 😄']
    ]);
  });

  it("gives an emoji line the message's direction", () => {
    expect(messageBlocks('تمام\n😄', false).flatMap(lines)).toEqual([
      ['rtl', 'تمام'],
      ['rtl', '😄']
    ]);
  });
});
