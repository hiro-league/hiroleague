"""Chat-answering behavior (``prefs.chat``). Split out of ``models.py`` for readability."""

from __future__ import annotations

from pydantic import BaseModel, Field

from .defaults import DEFAULT_CHAT_INSTRUCTIONS, DEFAULT_MANNERS_PROMPT, pref_field

# Conversation-history window kept per turn (short-term context for trim_history), counted in the
# person's messages and Hiro's replies only: tool calls and results don't count. Lives under
# ``chat`` (it feeds the chat answer + memory/knowledge retrieval), not under ``memory``.
DEFAULT_MAX_HISTORY_MESSAGES = 25
# The limits on one turn of Hiro (ChatPreferences notes).
DEFAULT_MAX_TOOL_ROUNDS = 10
DEFAULT_TURN_TIME_LIMIT_S = 120
# The window a message is answered in (ChatPreferences notes).
DEFAULT_ANSWER_WINDOW_MIN = 10
# How long a message Hiro sends keeps trying to reach a place that can't take it now (ChatPreferences notes).
DEFAULT_TRYING_HOURS = 10


class ChatPreferences(BaseModel):
    """Chat-answering behavior (the chat model answers; not the Ask knowledge answerer)."""

    # General answering instructions (Markdown), injected into the current user turn. Editable in
    # the Admin → Preferences → Agent tab. Broader than knowledge — may carry any answering guidance.
    instructions: str = Field(default=DEFAULT_CHAT_INSTRUCTIONS, title="Chat instructions")
    # Hiro's manners (Markdown), the same words in a reply and in a conversation Hiro starts: each prompt holds a place
    # for them (``{manners}``), and one saved without it gets them at its end (``context_assembly.with_manners``).
    manners: str = Field(default=DEFAULT_MANNERS_PROMPT, title="Manners")
    # Conversation-history window kept per turn by trim_history (short-term context). Feeds the chat
    # answer + memory/knowledge retrieval — a chat-answering concern, not a long-term memory one.
    max_messages: int = Field(
        default=DEFAULT_MAX_HISTORY_MESSAGES,
        ge=1,
        le=100,
        title="Conversation messages kept",
        description=(
            "How many of the latest messages (yours and Hiro's replies) Hiro keeps as context for the reply "
            "and for memory and knowledge. While you keep writing, with pauses under 5 minutes, the reply's grow to "
            "twice as many before they are cut back. Tool steps don't count, and whole exchanges are kept."
        ),
    )
    # When on, chat instructs the model to cite knowledge inline as [n] AND surfaces the source list
    # to the client (citation bridge on graph.reply.completed). Moved here from knowledge.chat.
    # Advanced: niche citation behavior hidden behind the "show advanced" toggle.
    cite_sources: bool = pref_field(
        advanced=True, default=False, title="Cite knowledge sources in chat replies"
    )
    # Global tools kill-switch for the chat agent. When off, no tools are bound to the chat model on
    # any turn (the chat page's per-message "disable tools" toggle can additionally opt out a single
    # turn). Gated at runtime in call_model. Default off — tools opt-in per workspace.
    tools_enabled: bool = Field(default=False, title="Enable agent tools in chat")
    # The names of Hiro's tools the owner switched off in Settings (Skills and tools): such a tool is in no turn, with
    # tools on or off. Empty by default; a name that isn't one of Hiro's tools is ignored (tools_offered). Saved whole:
    # the list is the setting.
    tools_off: list[str] = pref_field(
        write_whole=True,
        default_factory=list,
        title="Tools turned off",
        description="Hiro's tools switched off: Hiro never uses them.",
    )
    # The ids of the skills the owner switched off in Settings (Skills and tools), for everyone: such a skill is out of
    # Hiro's sight in every reply and wake until it is on again, and what Hiro knows for it is kept. Empty by default;
    # an id that is no skill is ignored (``services/skills/registry.for_hiro``). Saved whole, as the tools' list is.
    skills_off: list[str] = pref_field(
        write_whole=True,
        default_factory=list,
        title="Skills turned off",
        description="Hiro's skills switched off: Hiro doesn't see them.",
    )
    # The limits on one turn (advanced: the right values come from real use). A turn that keeps calling tools gets
    # one last answer without tools at the cap; a turn still without its reply at the time limit is stopped and the
    # person is told. 10 rounds is the common cap of agent runtimes; 120 s is several times the slowest reply seen
    # (about 15 s) and leaves room for a full run of tool rounds. The time counts until the reply is out: the
    # memory step after it runs on (it takes minutes).
    max_tool_rounds: int = pref_field(
        advanced=True,
        default=DEFAULT_MAX_TOOL_ROUNDS,
        ge=1,
        le=50,
        title="Tool rounds per turn",
        description="How many times one answer may use tools before Hiro answers with what it has.",
    )
    turn_time_limit_s: int = pref_field(
        advanced=True,
        default=DEFAULT_TURN_TIME_LIMIT_S,
        ge=10,
        le=1800,
        title="Time limit per answer (s)",
        description="Seconds Hiro may take to reply before the turn is stopped and the person is told.",
    )
    # How old a message may be when Hiro can answer it (Michel, Dec 3, 2026). Older ones, such as WhatsApp messages
    # held while the core was off, are not answered: each conversation gets one notice of what was missed, and the
    # person sends again what they still need. Advanced: the right value comes from real use.
    answer_window_min: int = pref_field(
        advanced=True,
        default=DEFAULT_ANSWER_WINDOW_MIN,
        ge=1,
        le=1440,
        title="Answer messages sent within (min)",
        description="An older message, such as one sent while Hiro was off, is not answered; the person is told it was missed.",
    )
    # How long a message Hiro sends keeps trying to reach a place that can't take it now: WhatsApp away, no device of
    # the person connected (Ground B, phase 10; Michel: 10 hours, the usual practice). A reply keeps its answer window.
    trying_hours: int = pref_field(
        default=DEFAULT_TRYING_HOURS,
        ge=1,
        le=72,
        title="How long a message keeps trying (hours)",
        description="A reminder or a notice that can't reach WhatsApp or the app now is tried again until then.",
    )
    # Placeholder until a real per-character/per-chat language setting exists; chat retrieval does
    # not constrain answer language today (the persona decides). Kept so it can be threaded later.
    preferred_answering_language: str = "en"
