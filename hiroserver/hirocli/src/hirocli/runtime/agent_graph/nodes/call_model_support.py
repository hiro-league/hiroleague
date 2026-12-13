"""Pure helpers for ``LLMNodes.call_model_node`` and the knowledge ``call_model``.

Split into two single-purpose functions (review §2.4) so the knowledge answer node can
reuse ``prepend_system`` without dragging in the chat-only turn-context injection.
"""

from __future__ import annotations

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage

from hiro_memory.replies import normalize_reply_content


def prepend_system(messages: list[AnyMessage], system_prompt: str | None) -> list[AnyMessage]:
    """Prepend a stable system message when ``system_prompt`` is non-empty.

    No-op when the prompt is empty/None — callers that need to enforce a non-empty
    persona should validate before calling.
    """
    if system_prompt:
        return [SystemMessage(content=system_prompt), *messages]
    return list(messages)


def enrich_last_human(messages: list[AnyMessage], turn_context: str, after: str = "") -> list[AnyMessage]:
    """Splice ephemeral turn context into the most recent human message in-place.

    The user text sits under a ``## Last User Message`` header, between the context before it (the instructions)
    and the context ``after`` it (what the searches found, the person, the skills), so the model sees it all as
    part of the current turn — never persisted into chat history.
    """
    context, after = turn_context.strip(), after.strip()
    if not (context or after):
        return list(messages)
    out = list(messages)
    for index in range(len(out) - 1, -1, -1):
        if isinstance(out[index], HumanMessage):
            user_text = normalize_reply_content(out[index].content)
            parts = (context, f"## Last User Message\n\n{user_text}", after)
            out[index] = HumanMessage(content="\n\n".join(part for part in parts if part))
            break
    return out


def stale_note(tool_name: str) -> str:
    """What the model sees instead of a live tool's result from an earlier turn.

    Worded as background for the model, not news: "Out of date: ... may no longer be true" read as a correction of its
    own earlier answer, and Hiro told the person its last message "wasn't a live read" after a plain "Hey" (live,
    Dec 7, 2026). The earlier read and the answer from it were right when made."""
    return (
        f"[Earlier read, not shown: this {tool_name} result came from an earlier turn. It was right when it was read, "
        f"and so was the answer given from it; the state may have changed since. Call {tool_name} again if this turn "
        "needs the current state. This note is for you only: don't mention it.]"
    )


def retire_live_results(messages: list[AnyMessage], live_tool_names: frozenset[str]) -> list[AnyMessage]:
    """Show live tools' results from earlier turns as out of date (Tool.agent_live).

    Reason: the conversation keeps every tool result, so a live read (who is home) from an
    earlier turn sat in the history looking current, and Hiro answered from it instead of
    reading again ("Maro is away" an hour after Maro came home). Results in the current turn
    (after the last human message) stay as they are. The stored history is not changed: this
    copy is only what the model is sent.
    """
    if not live_tool_names:
        return list(messages)
    last_human = next((i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage)), -1)
    # ToolMessages carry only the call id: map ids to tool names from the AI messages' calls.
    names_by_call: dict[str, str] = {}
    for message in messages[:last_human]:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                if call.get("id"):
                    names_by_call[str(call["id"])] = str(call.get("name") or "")
    out = list(messages)
    for index in range(max(last_human, 0)):
        message = out[index]
        if not isinstance(message, ToolMessage):
            continue
        name = message.name or names_by_call.get(message.tool_call_id, "")
        if name in live_tool_names:
            out[index] = ToolMessage(content=stale_note(name), tool_call_id=message.tool_call_id, name=name)
    return out


def inject_turn_context(
    messages: list[AnyMessage],
    turn_context: str,
    system_prompt: str | None,
    after: str = "",
) -> list[AnyMessage]:
    """Chat call_model's full input shape: enrich the last human turn + prepend persona.

    Composition over ``enrich_last_human`` + ``prepend_system`` so chat callers keep a
    single-line API; knowledge call_model uses ``prepend_system`` directly.
    """
    return prepend_system(enrich_last_human(messages, turn_context, after), system_prompt)


def closing_note(rounds: int) -> str:
    """What the model reads when a turn has used its tool rounds (``chat.max_tool_rounds``): answer now, no tools."""
    return (
        f"[This turn has used all {rounds} rounds of tools it may run: no more tools can run now. "
        "Answer the person now from what you already have. If something is left undone, say so briefly.]"
    )


def with_closing_note(messages: list[AnyMessage], rounds: int) -> list[AnyMessage]:
    """The turn's inputs with the closing note as a last user message. A user message, not a system one: some
    providers take a system message only first. Ephemeral, as the turn context: never stored in the history."""
    return [*messages, HumanMessage(content=closing_note(rounds))]
