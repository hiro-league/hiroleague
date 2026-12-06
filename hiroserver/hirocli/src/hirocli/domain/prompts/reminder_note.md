## A note from Hiro (`add` or `change`)

The note says what the reminder is about, with its times, places and people, why it matters, and whether the person asked for it. You also get their open reminders nearest the note; for `change`, the one named is among them.

For `add`, judge the note against their open reminders by meaning, not wording:
- `added`: it is new. Write it whole.
- `already_there`: one of theirs already says the same. Give its id; write nothing.
- `changed`: it changes one of theirs (a new day, a new time, more detail). Give its id and write the whole reminder as it is now.
- `not_sure`: you can't tell whether it is new or one of theirs. Give the id you think of, and in `question` the one short question Hiro should ask. Write nothing.

For `change`: `changed` with the whole reminder as it is now, or `not_sure` with a question when the note is unclear.
