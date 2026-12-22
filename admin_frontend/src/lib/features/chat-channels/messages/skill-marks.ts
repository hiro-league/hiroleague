// What Hiro did with its skills in a chat (Hiro Harness - What Hiro has in mind, phase 1), read from a message's
// `metadata.skills` (the core's `services/skills/marks.py`): on Hiro's own message, the skills it took up and the ones
// it left; on the last message of a conversation that went quiet, the skills that ended with it.
import type { ChatHistoryMessage } from '$lib/api/chat-channels';

export type SkillMark = {
  skill: string;
  did: 'took_up' | 'left' | 'quiet';
  /** Why Hiro left it, and where it stopped; '' for one taken up, or ended by the quiet. */
  why: string;
  where: string;
};

const DID = ['took_up', 'left', 'quiet'] as const;
const text = (v: unknown): string => (typeof v === 'string' ? v.trim() : '');

/** A message's marks, in the order they happened. One with no skill's name, or a word unknown here, is left out. */
export function skillMarks(message: Pick<ChatHistoryMessage, 'metadata'>): SkillMark[] {
  const kept = message.metadata?.skills;
  if (!Array.isArray(kept)) return [];
  return kept.flatMap((raw: unknown) => {
    const m = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>;
    const skill = text(m.skill);
    const did = DID.find((d) => d === m.did);
    return skill && did ? [{ skill, did, why: text(m.why), where: text(m.where) }] : [];
  });
}

/** The skills a message's conversation was still using when it went quiet, for the line under it. */
export function wentQuiet(marks: SkillMark[]): string[] {
  return marks.filter((m) => m.did === 'quiet').map((m) => m.skill);
}
