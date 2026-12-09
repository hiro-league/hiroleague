// mockup
// The first draft of memory extraction's prompt (Hiro Row 1 - Mind B - Design, "Draft prompts"), as
// the mock Settings fields show them. The real ones are preferences with these as their defaults, in phases 3 and 6.
const lines = (...l: string[]) => l.join(String.fromCharCode(10));

export const EXTRACTION_PROMPT = lines(
  'You keep two notes about {name}, from their talks with {character}.',
  'Today is {date}.',
  '',
  'ABOUT {name}          (lasting facts, each with an id)',
  'ON THEIR MIND         (things that fade, each with an id)',
  'QUESTIONS ASKED       (open ones)',
  'TRANSCRIPT            (the new exchanges, dated)',
  '',
  'Return edits only.',
  '- A lasting fact about them: add or change it. Reuse a heading',
  '  that fits, or make one.',
  '- Something that happened, is coming, or is going on, that they',
  '  would still care about tomorrow: add it with its kind, its date',
  '  if it has one, and "matters until": the day a close friend',
  '  would stop bringing it up.',
  '- An item the transcript shows is over: close it.',
  '- A question asked that they answered or refused: close it so.',
  '- Only what the person said. Nothing Hiro guessed.',
  '  Nothing new means no edits.'
);
