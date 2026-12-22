// What Hiro did with its skills in a chat (Hiro Harness - What Hiro has in mind, phase 1), read from a message's
// `metadata.skills` (the core's `services/skills/marks.py`): on Hiro's own message, the skills it took up and the ones
// it left; on the last message before a skill ended by itself, that skill: its conversation went quiet, or the owner
// switched it off.
import type { ChatHistoryMessage } from '$lib/api/chat-channels';

export type SkillMark = {
  skill: string;
  did: 'took_up' | 'left' | 'quiet' | 'off';
  /** Why Hiro left it, and where it stopped; '' for one taken up, or ended by itself. */
  why: string;
  where: string;
};

const DID = ['took_up', 'left', 'quiet', 'off'] as const;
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

const ENDED = { quiet: 'the conversation went quiet', off: 'switched off' } as const;

/** The marks of what Hiro did itself, for the lines on top of its message. */
export function byHiro(marks: SkillMark[]): SkillMark[] {
  return marks.filter((m) => !(m.did in ENDED));
}

/** The lines under a message for the skills that ended by themselves after it, one for each reason. */
export function endings(marks: SkillMark[]): string[] {
  return (['quiet', 'off'] as const).flatMap((did) => {
    const skills = marks.filter((m) => m.did === did).map((m) => m.skill);
    return skills.length ? [`${skills.join(', ')} ended · ${ENDED[did]}`] : [];
  });
}
