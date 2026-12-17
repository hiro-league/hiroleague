import { describe, expect, it } from 'vitest';
import { faceDoing, feelingOf, actionOf, stripSignOf, stripText, type PageState } from './face-doing';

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
  it('reads the feeling and its strength the message carries', () => {
    expect(feelingOf({ expression: { feeling: 'happy', strength: 0.7, by: 'mind' } })).toEqual({
      name: 'happy',
      strength: 0.7
    });
    expect(feelingOf({ expression: { feeling: 'concerned', strength: 0.3 } })).toEqual({
      name: 'concerned',
      strength: 0.3
    });
  });
  it('is at rest for a message with no feeling', () => {
    expect(feelingOf(undefined)).toEqual({ name: 'neutral', strength: 1 });
    expect(feelingOf({ said: { kind: 'reply' } })).toEqual({ name: 'neutral', strength: 1 });
    expect(feelingOf({ expression: 'happy' })).toEqual({ name: 'neutral', strength: 1 });
  });
  it('falls back to neutral for a feeling the body has no pose for', () => {
    expect(feelingOf({ expression: { feeling: 'angry', strength: 0.9 } })).toEqual({ name: 'neutral', strength: 1 });
  });
  it('takes full strength when none is given, and keeps it inside 0 to 1', () => {
    expect(feelingOf({ expression: { feeling: 'happy' } }).strength).toBe(1);
    expect(feelingOf({ expression: { feeling: 'happy', strength: 4 } }).strength).toBe(1);
    expect(feelingOf({ expression: { feeling: 'happy', strength: -1 } }).strength).toBe(0);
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
