import { describe, expect, it } from 'vitest';
import { faceDoing, mockFeeling, readingMs, type PageState } from './face-doing';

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

describe('readingMs', () => {
  it('stays within bounds', () => {
    expect(readingMs('ok')).toBe(1800);
    expect(readingMs('word '.repeat(500))).toBe(12000);
  });
});

describe('mockFeeling', () => {
  it('gives the same feeling for the same message', () => {
    expect(mockFeeling('abc')).toEqual(mockFeeling('abc'));
  });
  it('keeps strength between 0.6 and 1', () => {
    for (const id of ['a', 'b', 'c', 'd', 'e', 'f']) {
      const f = mockFeeling(id);
      expect(f.strength).toBeGreaterThanOrEqual(0.6);
      expect(f.strength).toBeLessThanOrEqual(1);
    }
  });
});
