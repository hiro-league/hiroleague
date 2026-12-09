"""Skills (Hiro Row 1 - Mind B): what Hiro does on purpose, held as guidance it reads when it picks one.

- ``registry.py``: finding the skills, their index lines, their status lines and their texts.
- ``about_you.py``: the About you skill's status line, registered here.
- ``in_use.py``: the skill a conversation has in use, read from the chat, and what a turn is shown of the skills.

Hiro reads a skill's text with one tool, ``skill_read`` (``tools/skills.py``); what a skill did with a person is in
``domain/skill_records.py``.
"""

from . import about_you, registry

# Register, don't branch: a skill's file names the code that builds its status line
registry.register_status(about_you.STATUS, about_you.status)
