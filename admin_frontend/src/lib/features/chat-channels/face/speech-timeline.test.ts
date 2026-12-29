import { describe, expect, it } from 'vitest';
import { beatsFrom, lineAt, piecesOf, timelineOf, wordAt, wordsSaid, type SpokenPiece } from './speech-timeline';

const words = (line: ReturnType<typeof lineAt>) => line?.words.map((w) => w.text).join(' ') ?? null;
const two: SpokenPiece[] = [
  { text: 'One two three four.', start_ms: 200, end_ms: 2200 },
  { text: 'Five six.', start_ms: 4000, end_ms: 5000 }
];
const said = { text: 'One two three four. https://example.com/a Five six 🎉', pieces: two };

describe('piecesOf', () => {
  it("reads a voice's pieces, without the voice's sound tags", () => {
    const kept = [{ ...two[0], text: '<laugh> One two three four.' }, two[1]];
    expect(piecesOf({ pieces: kept })).toEqual(two);
  });

  it('is nothing for a voice kept without them, or with ones out of order', () => {
    expect(piecesOf(undefined)).toBeNull();
    expect(piecesOf({ pieces: [] })).toBeNull();
    expect(piecesOf({ pieces: [{ text: 'a' }] })).toBeNull();
    expect(piecesOf({ pieces: [two[1], two[0]] })).toBeNull();
  });
});

describe('timelineOf', () => {
  it("keeps each piece's words inside their own piece, from its start to its end", () => {
    const t = timelineOf(said, 80, [], 5.2);
    expect(t.lines.map((l) => words(l))).toEqual(['One two three four.', 'Five six.']);
    expect(t.lines[0].words[0].at).toBeCloseTo(0.2);
    expect(t.lines[1].words[0].at).toBeCloseTo(4);
    const last = t.lines[0].beats.at(-1)!;
    expect(last.at + last.dur).toBeCloseTo(2.2); // ends with the sound, no pause left over
    expect(t.end).toBe(5.2);
  });

  it("spreads the message's own words over the whole voice when it has no pieces", () => {
    const t = timelineOf({ ...said, pieces: null }, 80, [], 10);
    expect(t.lines.map((l) => words(l))).toEqual(['One two three four.', 'Five six']);
    expect(t.lines[1].start).toBeCloseTo(5);
  });

  it('reads them at a speaking pace when there is no voice', () => {
    const t = timelineOf({ text: 'Hi. Bye.', pieces: null }, 80, [], null);
    expect(t.lines.map((l) => l.start)).toEqual([0, 1.5]);
    expect(t.end).toBe(3);
  });

  it('gives a word the same time and the same sounds however long the subtitles are', () => {
    const sounds = ['wˈʌn', 'tˈuː', 'θɹˈiː', 'fˈoːɹ', 'fˈaɪv', 'sˈɪksti'];
    const at = (max: number) => timelineOf(said, max, sounds, 5.2).lines.flatMap((l) => l.words.map((w) => +w.at.toFixed(3)));
    expect(timelineOf(said, 12, sounds, 5.2).lines.length).toBeGreaterThan(2);
    expect(at(12)).toEqual(at(80));
    expect(wordsSaid(said.text, two)).toHaveLength(sounds.length);
  });

  it('has no subtitle for a message with no words', () => {
    expect(lineAt(timelineOf({ text: '🎉', pieces: null }, 80, [], 3), 1)).toBeNull();
  });
});

describe("a voice that tells its words' times", () => {
  const timed = (words: [string, number, number][]): SpokenPiece[] => [
    { text: 'One — "two", three.', start_ms: 100, end_ms: 3000, words: words.map(([text, start_ms, end_ms]) => ({ text, start_ms, end_ms })) }
  ];
  const at = (pieces: SpokenPiece[], sounds: string[] = []) => timelineOf({ text: '', pieces }, 80, sounds, 3).lines[0];
  const spread = at(timed([])).words.map((w) => w.at);

  it('lights each word when it is said, its mouth inside it', () => {
    const line = at(piecesOf({ pieces: timed([['One', 100, 400], ['two,', 1500, 1700], ['three.', 2000, 3000]]) })!, ['', '', 'tˈuː', 'θɹˈiːə.a']);
    expect(line.words.map((w) => [w.text, w.at])).toEqual([['One', 0.1], ['—', 0.1], ['"two",', 1.5], ['three.', 2]]);
    expect(line.beats.map((b) => [+b.at.toFixed(2), +b.dur.toFixed(2)])).toEqual([[0.1, 0.3], [1.5, 0.2], [2, 0.5], [2.5, 0.5]]);
  });

  it('spreads them when the words told are others, or fewer, or more', () => {
    const one: [string, number, number] = ['One', 100, 400];
    const two: [string, number, number] = ['two', 1500, 1700];
    for (const words of [[one, two], [one, two, ['tree', 2000, 3000]], [one, two, ['three', 2000, 2500], ['four', 2500, 3000]]] as (typeof one)[][])
      expect(at(timed(words)).words.map((w) => w.at)).toEqual(spread);
  });

  it("doesn't use times that go back", () => {
    expect(piecesOf({ pieces: timed([['One', 400, 500], ['two', 100, 200]]) })![0].words).toBeUndefined();
  });
});

describe('at a moment', () => {
  const t = timelineOf(said, 80, [], 5.2);
  it('shows the first subtitle from the start, and holds one through the pause after it', () => {
    expect([words(lineAt(t, 0)), wordAt(t.lines[0], 0)]).toEqual(['One two three four.', -1]);
    expect([words(lineAt(t, 3)), wordAt(t.lines[0], 3)]).toEqual(['One two three four.', 3]);
    expect([words(lineAt(t, 4.01)), wordAt(t.lines[1], 4.01)]).toEqual(['Five six.', 0]);
  });

  it('gives the mouth what is still to come, faster at a higher speed', () => {
    const line = t.lines[1];
    const [first, second] = line.beats;
    expect(beatsFrom(line, second.at, 2)).toEqual([{ ...second, at: 0, dur: second.dur / 2 }]);
    expect(beatsFrom(line, first.at + 0.1, 1)[0].at).toBeCloseTo(-0.1); // being said already
  });
});
