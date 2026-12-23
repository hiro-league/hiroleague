"""Skills (Hiro Row 1 - Mind B): what Hiro does on purpose, held as guidance it reads when it picks one.

- ``registry.py``: finding the skills, their index lines and their texts, and which are switched off.
- ``status.py``: a skill's status line for one person, the same code for every skill.
- ``loaded.py``: the rules on a skill in use, and a running turn's own set.
- ``facts.py``: which of the facts Hiro knows about a person a turn shows, and what each heading is called.
- ``look_up.py``: what a look up answers: a heading outside its skill, or the earlier part of the conversation.
- ``uses.py``: which skills are in use in a conversation, and which have gone quiet with it.
- ``marks.py``: what Hiro did with its skills on a chat's messages, for the owner.

Hiro reads a skill's text with ``skill_read`` and leaves it with ``skill_leave`` (``tools/skills.py``); what a skill did
with a person is its record: its uses (``domain/skill_uses.py``) and its questions (``domain/skill_records.py``).
"""
