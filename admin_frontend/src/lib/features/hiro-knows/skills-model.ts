// The Memories page's Skills tab (Hiro Row 1 - Mind B): how a record entry's ending reads. The core keeps how an
// entry ended in the skill's own word ('' while it is open); the page only words and colours it.
import type { BadgeVariant } from '$kit/components/ui/badge/index.js';
import type { PersonSkillData, SkillEntryData } from '$lib/api/person-memory';

const VARIANT: Record<string, BadgeVariant> = { open: 'warning', answered: 'secondary', refused: 'outline' };

/** An entry's ending as its badge shows it: "Open", or the skill's word with a capital. */
export function endingOf(entry: Pick<SkillEntryData, 'ended'>): { label: string; variant: BadgeVariant } {
  const word = entry.ended.trim() || 'open';
  return { label: word.charAt(0).toUpperCase() + word.slice(1), variant: VARIANT[word] ?? 'secondary' };
}

/** The skill shown: the one picked, or the first when it isn't among them (another person, a skill gone). */
export const shownSkill = (skills: PersonSkillData[], picked: string): PersonSkillData | undefined =>
  skills.find((s) => s.id === picked) ?? skills[0];
