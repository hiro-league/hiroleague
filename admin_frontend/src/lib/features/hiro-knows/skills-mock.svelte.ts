// mockup
// The Memories page's Skills tab (Hiro Row 1 - Mind B): the made-up person picked and that person's mock skills.
// Nothing here is read from the core.
import { mockKnowledge, MOCK_PEOPLE } from './hiro-knows-mock';

export class SkillsMock {
  readonly now = Date.now();
  readonly people = MOCK_PEOPLE;
  person = $state(MOCK_PEOPLE[0].id);

  private all = mockKnowledge(this.now);
  readonly known = $derived(this.all[this.person]);

  /** The skill shown; the person's first when the one picked is not theirs. */
  skillId = $state('');
  readonly skill = $derived(this.known.skills.find((s) => s.id === this.skillId) ?? this.known.skills[0]);
}
