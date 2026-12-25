import { describe, expect, it } from 'vitest';
import {
  actionOf,
  expressionSettled,
  faceDoing,
  feelingIn,
  feelingOf,
  lateWhen,
  stripSignOf,
  stripText,
  type PageState
} from './face-doing';

const rest: PageState = {
  drafting: false,
  recording: false,
  agentTyping: false,
  voicePlaying: false,
  reading: false
};

describe('faceDoing', () => {
  it('rests when nothing happens', () => {
    expect(faceDoing(rest)).toBe('idle');
  });
  it('listens while the person types or records', () => {
    expect(faceDoing({ ...rest, drafting: true })).toBe('listening');
    expect(faceDoing({ ...rest, recording: true })).toBe('listening');
  });
  it('thinks from the send until the reply arrives', () => {
    expect(faceDoing({ ...rest, agentTyping: true, drafting: true })).toBe('thinking');
  });
  it('speaks while a voice plays or the reading time runs', () => {
    expect(faceDoing({ ...rest, voicePlaying: true, agentTyping: true })).toBe('speaking');
    expect(faceDoing({ ...rest, reading: true })).toBe('speaking');
  });
});

describe('stripText', () => {
  it('says what Hiro is doing while it thinks or speaks, its name otherwise', () => {
    expect(stripText('thinking')).toBe('Thinking');
    expect(stripText('speaking')).toBe('Talking');
    expect(stripText('listening')).toBe('I am Hiro');
    expect(stripText('idle')).toBe('I am Hiro');
  });
});

describe('feelingOf', () => {
  const KNOWN = ['neutral', 'happy', 'concerned', 'heartbroken'];
  it('reads the feeling and its strength the message carries', () => {
    expect(feelingOf({ expression: { feeling: 'happy', strength: 0.7, by: 'mind' } }, KNOWN)).toEqual({
      name: 'happy',
      strength: 0.7
    });
    expect(feelingOf({ expression: { feeling: 'concerned', strength: 0.3 } }, KNOWN)).toEqual({
      name: 'concerned',
      strength: 0.3
    });
  });
  it('is at rest for a message with no feeling', () => {
    expect(feelingOf(undefined, KNOWN)).toEqual({ name: 'neutral', strength: 1 });
    expect(feelingOf({ said: { kind: 'reply' } }, KNOWN)).toEqual({ name: 'neutral', strength: 1 });
    expect(feelingOf({ expression: 'happy' }, KNOWN)).toEqual({ name: 'neutral', strength: 1 });
  });
  it('shows any feeling the body has, beyond the first few', () => {
    expect(feelingOf({ expression: { feeling: 'heartbroken', strength: 0.6 } }, KNOWN)).toEqual({
      name: 'heartbroken',
      strength: 0.6
    });
  });
  it('falls back to neutral for a feeling the body has no pose for', () => {
    expect(feelingOf({ expression: { feeling: 'angry', strength: 0.9 } }, KNOWN)).toEqual({ name: 'neutral', strength: 1 });
  });
  it('takes full strength when none is given, and keeps it inside 0 to 1', () => {
    expect(feelingOf({ expression: { feeling: 'happy' } }, KNOWN).strength).toBe(1);
    expect(feelingOf({ expression: { feeling: 'happy', strength: 4 } }, KNOWN).strength).toBe(1);
    expect(feelingOf({ expression: { feeling: 'happy', strength: -1 } }, KNOWN).strength).toBe(0);
  });
});

describe('stripSignOf', () => {
  const KNOWN = ['no', 'yes'];

  it("reads the sign a message's expression carries", () => {
    expect(stripSignOf({ expression: { feeling: 'happy', strip: 'yes' } }, KNOWN)).toBe('yes');
  });

  it('has none when the message carries none, or a key the body does not draw', () => {
    expect(stripSignOf(undefined, KNOWN)).toBeNull();
    expect(stripSignOf({ expression: { feeling: 'happy' } }, KNOWN)).toBeNull();
    expect(stripSignOf({ expression: { strip: 'fireworks' } }, KNOWN)).toBeNull();
    expect(stripSignOf({ expression: 'yes' }, KNOWN)).toBeNull();
  });
});

describe('actionOf', () => {
  const known = ['laughing'];
  it('reads an action the body plays, with when and the expression strength', () => {
    expect(actionOf({ expression: { feeling: 'happy', strength: 0.5, action: { name: 'laughing', when: 'after' } } }, known)).toEqual({
      name: 'laughing',
      when: 'after',
      strength: 0.5
    });
  });
  it('plays before the words when when is missing or unknown', () => {
    expect(actionOf({ expression: { action: { name: 'laughing', when: 'sometime' } } }, known)).toEqual({
      name: 'laughing',
      when: 'before',
      strength: 1
    });
  });
  it('is none for no expression, no action, or a key the body does not play', () => {
    expect(actionOf(undefined, known)).toBeNull();
    expect(actionOf({ expression: { feeling: 'happy' } }, known)).toBeNull();
    expect(actionOf({ expression: { action: { name: 'juggling' } } }, known)).toBeNull();
  });
});

describe("a person's message's reaction (phase 10)", () => {
  const KNOWN = ['neutral', 'happy', 'surprised'];
  const reacted = { reaction: { feeling: 'surprised', strength: 0.5, by: 'model', action: { name: 'laughing' } } };

  it('reads the reaction under its own key, its action before the words', () => {
    expect(feelingIn(reacted, KNOWN, 'reaction')).toEqual({ name: 'surprised', strength: 0.5 });
    expect(actionOf(reacted, ['laughing'], 'reaction')).toEqual({ name: 'laughing', when: 'before', strength: 0.5 });
    expect(feelingIn(reacted, KNOWN)).toBeNull(); // the reply's key is another
  });

  it('a reply whose feeling was switched off carries none, so the face is left as it is', () => {
    const acted = { expression: { by: 'mind', action: { name: 'laughing', when: 'during' } } };
    expect(feelingIn(acted, KNOWN)).toBeNull();
    expect(feelingOf(acted, KNOWN)).toEqual({ name: 'neutral', strength: 1 });
  });
});

describe('a feeling that lands after its reply', () => {
  it('is settled once the message carries it, or why it shows none', () => {
    expect(expressionSettled(undefined)).toBe(false);
    expect(expressionSettled({ said: { kind: 'reply' } })).toBe(false);
    expect(expressionSettled({ expression: { feeling: 'happy' } })).toBe(true);
    expect(expressionSettled({ not_shown: { feeling: { why: 'unsure' } } })).toBe(true);
  });

  it('plays its action where the words still leave room for it', () => {
    expect(lateWhen('before', 'to come')).toBe('during');
    expect(lateWhen('before', 'being said')).toBe('during');
    expect(lateWhen('after', 'being said')).toBe('after');
    expect(lateWhen('after', 'over')).toBe('now');
    expect(lateWhen('during', 'over')).toBe('now');
  });
});
