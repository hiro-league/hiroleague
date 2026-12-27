"""LLM node group — bound chat model invocation + tool dispatch loop.

Split out of the old monolithic ``ConversationNodes`` (review §1.5).

- ``call_model`` — invoke the bound chat model with persona + turn context
- ``tools`` — dispatch any tool calls the model emitted
- ``should_continue`` (router) — to ``tools`` while the model keeps calling them, else the turn is ``ANSWERED``:
  each graph says where an answered turn goes (the reply's ``memory_out``, the initiation turn's ``decide``)
- ``after_tools`` (router) — back to ``call_model``, or to ``last_answer`` once the turn has run
  ``chat.max_tool_rounds`` rounds of tools
- ``last_answer`` — one last call that answers from what the turn has, with no tool run: a turn
  that keeps calling tools ends with a reply, never in silence

Holds the model + tool wiring from ``ChatGraphConfig``: ``_model``, the model bound to each set of tools a
turn is offered (``state["tools_offered"]``: the ones its person may use, Permissions phase 4), ``_tools_by_name``
(dispatch table). No retry policy at the graph layer —
the chat model client owns its own back-off, and a graph-level retry would double-charge
tokens.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any

from hiro_commons.log import Logger
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langchain_core.messages.utils import count_tokens_approximately
from langgraph.types import StreamWriter

from ..config import ChatGraphConfig
from ..events import GRAPH_LLM_TRYING_AGAIN, GRAPH_LLM_USAGE, GRAPH_TOOL_COMPLETED
from ..graph_kit import (
    IDENTITY_PEER_KEYS,
    emit,
    emit_for,
    tool_args_one_line,
    tool_call_args,
    tool_call_id,
    tool_call_name,
    tool_result_bounded,
)
from hiro_memory.replies import answered_by, llm_usage_payload, normalize_reply_content
from hiro_memory.ledger import graph_logged, observe, record_child
from ....domain.expression import says_nothing
from ....services.ai_ask.backups import WithBackups
from ....tools.base import ToolAnswer
from ....tools.langchain_adapter import HIRO_TOOL
from ....tools.rights import ToolRefused, not_offered
from ..node_group import NodeGroup
from ..state import GraphState
from ._helpers import _error_slug
from ..cache_marks import fitted, turn_message
from .call_model_support import inject_turn_context, retire_live_results, with_closing_note

if TYPE_CHECKING:
    from ..services import AgentServices

log = Logger.get("AGENT.GRAPH")

# What the person reads when the last answer comes back empty (the model kept asking for tools instead of writing).
LAST_ANSWER_FALLBACK = (
    "I couldn't finish this in the steps I'm allowed for one answer. Please try again, or ask for less at once."
)


@dataclass(frozen=True)
class _ToolRun:
    """What became of one tool call: completed, refused or failed, and what the model reads of it."""

    status: str
    content: str
    error: str | None
    beside: dict[str, Any]  # what the record keeps beside the answer (ToolAnswer)
    elapsed_ms: int


def _llm_decision(message: AIMessage) -> tuple[str, str]:
    tool_calls = getattr(message, "tool_calls", None) or []
    if tool_calls:
        return "tool_call", tool_call_name(tool_calls[0])
    content = normalize_reply_content(message.content)
    if content.strip():
        return "text_reply", "ok"
    return "empty", "no_content"


def _has_words_or_calls(message: AIMessage) -> bool:
    """Whether an answer is one: words or an emoji for the person, or a tool to run. Pure."""
    return bool(getattr(message, "tool_calls", None)) or not says_nothing(normalize_reply_content(message.content))


def _without_tool_calls(response: AIMessage) -> AIMessage:
    """The last answer as stored: its text only. A tool it still asks for never runs, and a stored call with no
    result would break the next turn's history; with no text, the person reads ``LAST_ANSWER_FALLBACK``."""
    text = normalize_reply_content(response.content).strip()
    dropped = [tool_call_name(c) or "unknown" for c in (response.tool_calls or [])]
    if says_nothing(text):  # nothing, or the reply's form with nothing in it
        log.warning(
            "⚠️ Last answer came back with no text — the person gets the fallback words",
            asked_tools=dropped,
        )
        text = LAST_ANSWER_FALLBACK
    elif dropped:
        # Ground B: the tools the last answer still asked for were dropped without a word; say which, so a turn that
        # ran out of rounds mid-task shows in the problems
        log.warning(
            f"⚠️ Last answer still asked for {', '.join(dropped)} — not run, the turn used its tool rounds",
            asked_tools=dropped,
        )
    if not response.tool_calls and text == response.content:
        return response
    # A new message with no id of its own: the history's reducer replaces a message that shares an id.
    return AIMessage(
        content=text,
        response_metadata=response.response_metadata,
        usage_metadata=response.usage_metadata,
    )


def _last_human_message_preview(messages: list[AnyMessage]) -> str:
    from langchain_core.messages import HumanMessage

    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return normalize_reply_content(message.content)
    return normalize_reply_content(messages[-1].content) if messages else ""


def _tool_calls_preview(tool_calls: list[dict[str, Any]]) -> str:
    if not tool_calls:
        return "reply: <empty>"
    names = [tool_call_name(call) or "unknown" for call in tool_calls[:4]]
    return f"tool_calls: {len(tool_calls)}; " + ", ".join(names)


def _tool_input_preview(tool_name: str, args: dict[str, Any]) -> str:
    try:
        arg_text = json.dumps(args, ensure_ascii=False, default=str)
    except TypeError:
        arg_text = str(args)
    return f"{tool_name or 'unknown'} args: {arg_text}"


def _tool_result_content(result: Any) -> str:
    if isinstance(result, str):
        return result
    try:
        return json.dumps(result, ensure_ascii=False, default=str)
    except TypeError:
        return str(result)


# The router's word for a turn whose model answered (it asked for no tool): its graph maps it to the step after
ANSWERED = "answered"

# The models bound to a set of tools kept at once (one per set of rights, tools on or off, apps connected)
_BOUND_CACHE_MAX = 32


class LLMNodes(NodeGroup):
    """Model-bound LLM and tool nodes — constructed per ``build(config)``."""

    def __init__(self, services: "AgentServices", config: ChatGraphConfig) -> None:
        super().__init__(services)
        self._model_id = config.model_id
        self._system_prompt = config.system_prompt
        self._temperature = config.temperature
        self._max_tokens = config.max_tokens
        self._thinking = config.thinking
        self._tools = config.tools
        self._model = config.model
        self._tools_by_name = {getattr(t, "name", ""): t for t in config.tools}
        # The model bound to each set of tools a turn is offered (few: one per set of rights, tools on or off)
        self._bound_by_offer: dict[tuple[frozenset[str], tuple[tuple[str, str], ...]], Any] = {}
        # Live tools (Tool.agent_live): their results from earlier turns reach the model as out of date.
        self._live_tool_names = config.live_tool_names

    def bound_for(self, offered: Any, descriptions: Any = None) -> Any:
        """The model with the tools this turn is offered: those its person may use (the agent manager decides, the
        ones available always alone when tools are off for the turn), each with this turn's description where it has
        one built from live state. None offered: the plain model. The same names and descriptions bind once, so two
        turns under the same switches send the same tools in the same order."""
        names = frozenset(offered or ())
        texts = {n: d for n, d in (descriptions or {}).items() if n in names}
        key = (names, tuple(sorted(texts.items())))
        bound = self._bound_by_offer.get(key)
        if bound is None:
            chosen = [
                t.model_copy(update={"description": texts[t.name]}) if getattr(t, "name", "") in texts else t
                for t in self._tools if getattr(t, "name", "") in names
            ]
            bound = self._model.bind_tools(chosen) if chosen else self._model
            # A description follows the apps connected, so old ones go: the cache holds the few sets in use
            if len(self._bound_by_offer) >= _BOUND_CACHE_MAX:
                self._bound_by_offer.clear()
            self._bound_by_offer[key] = bound
        return bound

    def is_active(self, label: str) -> bool:
        """``tools`` and ``last_answer`` are registered only when the build config supplied a non-empty tool list."""
        if label in ("tools", "last_answer"):
            return bool(self._tools)
        return True

    @staticmethod
    def should_continue(state: GraphState) -> str:
        """Tools-loop conditional edge: route to ``tools`` when the LLM asked for one, else the turn is
        :data:`ANSWERED`."""
        msgs = state.get("messages", []) or []
        if not msgs:
            return ANSWERED
        last = msgs[-1]
        if isinstance(last, AIMessage) and last.tool_calls:
            return "tools"
        return ANSWERED

    @staticmethod
    def after_tools(state: GraphState) -> str:
        """After a round of tools: back to ``call_model``, or to ``last_answer`` once the turn has run its cap of
        rounds (``chat.max_tool_rounds``, set in the state at the turn's start)."""
        rounds = int(state.get("tool_rounds") or 0)
        cap = int(state.get("max_tool_rounds") or 0)
        if cap and rounds >= cap:
            log.warning(
                f"🛑 Turn reached its cap of {cap} tool rounds — answering without tools",
                inbound_id=state.get("inbound_id", ""),
                rounds=rounds,
                cap=cap,
            )
            return "last_answer"
        return "call_model"

    @graph_logged(captures={"usage", "decision"}, on_error="raise")
    async def call_model_node(self, state: GraphState, writer: StreamWriter) -> dict[str, Any]:
        return await self._call_model(state, writer, closing=False)

    @graph_logged(captures={"usage", "decision"}, on_error="raise")
    async def last_answer_node(self, state: GraphState, writer: StreamWriter) -> dict[str, Any]:
        """The turn's last call, at its cap of tool rounds: the model answers from what it has. Nothing it asks for
        runs; its answer is stored with no tool call, so the history stays whole for the next turn."""
        return await self._call_model(state, writer, closing=True)

    async def _call_model(self, state: GraphState, writer: StreamWriter, *, closing: bool) -> dict[str, Any]:
        messages: list[AnyMessage] = list(state.get("messages", []) or [])
        if not messages:
            observe(
                decision=("empty", "no_messages"),
                input="messages: 0",
                output="reply: <empty>",
            )
            return {}
        # Persona stays a stable system message (cache-friendly). The per-turn context block
        # (memory + knowledge + citation), assembled once by compose_context into
        # ``turn_context`` and ``turn_context_after``, is injected ephemerally into the current user turn,
        # around the person's message, so it sits next to the query and never persists in ``messages``.
        # Both are absent for non-chat variants that skip compose_context.
        turn_context = (state.get("turn_context") or "").strip()
        # Live tools' earlier results go to the model as "out of date, read again" (not stored).
        inputs = inject_turn_context(
            retire_live_results(messages, self._live_tool_names), turn_context, self._system_prompt,
            after=state.get("turn_context_after") or "",
        )
        # Claude is asked to keep the parts the next call will start with too (``cache_marks.py``); a backup of another
        # provider gets the same messages without the marks
        fit = partial(fitted, marks=state.get("cache_marks"), turn_at=turn_message(inputs))
        if closing:
            inputs = with_closing_note(inputs, int(state.get("tool_rounds") or 0))
        # Preview the clean stored turn (not the enriched copy) + the tuning that ran. Model
        # is in the model column, so it's not repeated here.
        tuning = (
            f" · temp={self._temperature} max_tokens={self._max_tokens} thinking={self._thinking or 'off'}"
            if self._temperature is not None
            else ""
        )
        observe(input=f"text: {_last_human_message_preview(messages)}{tuning}")
        input_estimate = count_tokens_approximately(inputs)
        log.fineinfo(
            "call_model — input · count=%d tokens≈%d",
            len(inputs), input_estimate,
        )
        # Resolve identity up-front so a failed call still records WHICH model broke (the ledger
        # wrapper otherwise stamps only the exception class name, e.g. "googlegenerativeai").
        effective_model = self._model_id or str(state.get("model_id") or "")
        provider = effective_model.split(":", 1)[0] if ":" in effective_model else ""
        # Only the tools this turn is offered: the ones its person may use (the always-on ones alone when tools are
        # off for the turn), so the model never asks for what it would be refused.
        active = self.bound_for(state.get("tools_offered"), state.get("tool_descriptions"))
        empties: list[AIMessage] = []
        try:
            # A fix: an empty answer ended the turn with the fixed "please try again" words. Hiro asks once more, then
            # its backups, and those words go only when every one came back empty
            response = await WithBackups.of(active, effective_model).ask_until(
                inputs, _has_words_or_calls, again=lambda: emit_for(writer, state, GRAPH_LLM_TRYING_AGAIN, {}),
                empties=empties, fit=fit)
        except Exception as exc:
            self._count_empties(empties, state, writer, effective_model, input_estimate)
            # Record which model failed (the wrapper can't), then fail() adds decision + message;
            # re-raise so failure semantics are unchanged.
            observe(
                usage={"provider": provider, "model": effective_model},
                fail={"code": _error_slug(exc), "message": str(exc)},
            )
            raise
        self._count_empties(empties, state, writer, effective_model, input_estimate)
        if not _has_words_or_calls(response):
            response = response.model_copy(update={"content": ""})  # the form around no words is no answer either
        # A backup may have answered (Ground B): the ledger names the model that did
        ran_on = answered_by(response, effective_model)
        if ran_on != effective_model:
            effective_model = ran_on
            provider = effective_model.split(":", 1)[0] if ":" in effective_model else ""
        usage_payload = llm_usage_payload(
            response,
            inbound_id=state.get("inbound_id", ""),
            chat_channel_id=int(state.get("chat_channel_id") or 0),
            model_id=effective_model,
            estimated_input_tokens=input_estimate,
        )
        if closing:
            response = _without_tool_calls(response)
        decision_kind, decision_detail = _llm_decision(response)
        if closing:
            decision_kind = "last_answer"
        reply_preview = normalize_reply_content(response.content)
        observe(
            usage={
                "provider": provider,
                "model": effective_model,
                "input_tokens": int(usage_payload.get("input_tokens") or input_estimate or 0),
                "output_tokens": int(usage_payload.get("output_tokens") or 0),
                "cached_input_tokens": int(usage_payload.get("cached_input_tokens") or 0),
                "cache_write_5m_tokens": int(usage_payload.get("cache_write_5m_tokens") or 0),
                "cache_write_1h_tokens": int(usage_payload.get("cache_write_1h_tokens") or 0),
                "reasoning_tokens": int(usage_payload.get("reasoning_tokens") or 0),
            },
            decision=(decision_kind, decision_detail),
            output=(
                f"reply: {reply_preview}"
                if reply_preview.strip()
                else _tool_calls_preview(getattr(response, "tool_calls", None) or [])
            ),
        )
        emit(writer, GRAPH_LLM_USAGE, usage_payload)
        return {"messages": [response]}

    @staticmethod
    def _count_empties(empties: list[AIMessage], state: GraphState, writer: StreamWriter, model_id: str,
                       input_estimate: int) -> None:
        """The empty answers Hiro asked again after: each was paid for, so each has its row under the call's and
        counts in the turn's tokens and cost."""
        for reply in empties:
            ran_on = answered_by(reply, model_id)
            usage = llm_usage_payload(reply, inbound_id=state.get("inbound_id", ""),
                                      chat_channel_id=int(state.get("chat_channel_id") or 0), model_id=ran_on,
                                      estimated_input_tokens=input_estimate)
            record_child(
                node="empty_answer",
                captures={"usage", "decision"},
                usage={
                    "provider": ran_on.split(":", 1)[0] if ":" in ran_on else "",
                    "model": ran_on,
                    "input_tokens": int(usage.get("input_tokens") or input_estimate or 0),
                    "output_tokens": int(usage.get("output_tokens") or 0),
                    "cached_input_tokens": int(usage.get("cached_input_tokens") or 0),
                    "cache_write_5m_tokens": int(usage.get("cache_write_5m_tokens") or 0),
                    "cache_write_1h_tokens": int(usage.get("cache_write_1h_tokens") or 0),
                    "reasoning_tokens": int(usage.get("reasoning_tokens") or 0),
                },
                decision=("empty", "asked_again"),
                output="reply: <empty>",
            )
            emit(writer, GRAPH_LLM_USAGE, usage)

    @graph_logged(captures={"decision"}, flush=False, on_error="degrade")
    async def tools_node(self, state: GraphState, writer: StreamWriter) -> dict[str, Any]:
        out = await self._run_tools(state, writer)
        if out is None:
            return {}
        # One more round of tools in this turn (after_tools reads it against chat.max_tool_rounds)
        return {"messages": out, "tool_rounds": int(state.get("tool_rounds") or 0) + 1}

    async def _run_calls(self, calls: list[Any], offered: frozenset[str]) -> list[_ToolRun]:
        """Run the calls of one answer, in the order the model gave them; those side by side in it that may run
        beside each other (``Tool.runs_beside``) run at the same time. Their results keep the model's order."""
        ran: list[_ToolRun] = []
        together: list[Any] = []
        for call in calls:
            if self._runs_beside(call, offered):
                together.append(call)
                continue
            ran += await asyncio.gather(*(self._run_call(c, offered) for c in together))
            together = []
            ran.append(await self._run_call(call, offered))
        return ran + await asyncio.gather(*(self._run_call(c, offered) for c in together))

    def _runs_beside(self, call: Any, offered: frozenset[str]) -> bool:
        name = tool_call_name(call)
        tool = self._tools_by_name.get(name) if name in offered else None
        source = (tool.metadata or {}).get(HIRO_TOOL) if tool is not None else None
        return source is not None and source.runs_beside(tool_call_args(call))

    async def _run_call(self, call: Any, offered: frozenset[str]) -> _ToolRun:
        """Run one tool call; a refusal or a failure is an outcome the model reads, never raised."""
        tool_name = tool_call_name(call)
        tool = self._tools_by_name.get(tool_name)
        started = time.perf_counter()
        status = "completed"
        error: str | None = None
        beside: dict[str, Any] = {}
        try:
            if tool is None or tool_name not in offered:
                # A name that isn't one of the turn's tools (a command Hiro can't use, or no command at all) is
                # never run and is no failure: the model gets the refusal as words, like any refusal
                # A tool of a feature the owner switched off says so, and that nothing was done
                source = (tool.metadata or {}).get(HIRO_TOOL) if tool is not None else None
                raise not_offered(tool_name, source)
            result = await tool.ainvoke(tool_call_args(call))
            if isinstance(result, ToolAnswer):
                beside = {k: v for k, v in (("later", result.later), ("kept", result.kept)) if v}
                result = result.text
            content = _tool_result_content(result)
        except ToolRefused as exc:
            # Expected: the turn's person may not do this (Permissions phase 4). The model passes the words on.
            log.info(
                f"🚫 Tool refused — {tool_name}",
                tool=tool_name,
                reason=exc.reason,
                words=exc.words,
            )
            status = "refused"
            error = exc.words
            content = f"Not allowed: {exc.words}"
        except Exception as exc:
            log.warning("A tool call failed — the model gets the error instead of a result", tool=tool_name, exc_info=True)
            status = "failed"
            error = str(exc)
            content = f"Error: {error}"
        return _ToolRun(status, content, error, beside, int((time.perf_counter() - started) * 1000))

    async def _run_tools(self, state: GraphState, writer: StreamWriter) -> list[ToolMessage] | None:
        messages: list[AnyMessage] = list(state.get("messages", []) or [])
        if not messages:
            return None
        last = messages[-1]
        if not isinstance(last, AIMessage) or not last.tool_calls:
            return None

        out: list[ToolMessage] = []
        offered = frozenset(state.get("tools_offered") or ())
        calls = list(last.tool_calls)
        for idx, (call, ran) in enumerate(zip(calls, await self._run_calls(calls, offered), strict=True)):
            call_id = tool_call_id(call)
            tool_name = tool_call_name(call)
            args = tool_call_args(call)
            status, content, error, beside, elapsed_ms = ran.status, ran.content, ran.error, ran.beside, ran.elapsed_ms
            if status == "refused":
                # A refusal is an outcome, not a failure: the step ran and said no
                record_child(
                    node=f"tools/{_error_slug(tool_name) or 'unknown'}",
                    status="ok",
                    elapsed_ms=elapsed_ms,
                    branch_index=idx,
                    input=_tool_input_preview(tool_name, args),
                    output=f"refused: {error}",
                    decision=("refused", "not_allowed"),
                )
            elif status == "completed":
                record_child(
                    node=f"tools/{_error_slug(tool_name) or 'unknown'}",
                    status="ok",
                    elapsed_ms=elapsed_ms,
                    branch_index=idx,
                    input=_tool_input_preview(tool_name, args),
                    output=f"result: {content}",
                    decision=("ok", "ok"),
                )
            else:
                record_child(
                    node=f"tools/{_error_slug(tool_name) or 'unknown'}",
                    status="error",
                    elapsed_ms=elapsed_ms,
                    branch_index=idx,
                    input=_tool_input_preview(tool_name, args),
                    output=f"error: {error}",
                    fail={"code": _error_slug(error or "tool_error"), "decision": "client_error"},
                )
            emit_for(
                writer,
                state,
                GRAPH_TOOL_COMPLETED,
                {
                    "tool_call_id": call_id,
                    "tool_name": tool_name,
                    "status": status,
                    "elapsed_ms": elapsed_ms,
                    "error": error,
                    "args": tool_args_one_line(args),
                    "result": tool_result_bounded(content)
                    if status == "completed"
                    else None,
                    **beside,
                },
                identity_keys=IDENTITY_PEER_KEYS,
            )
            out.append(
                ToolMessage(
                    content=content,
                    tool_call_id=call_id or tool_name,
                    # The tool's name, so later turns can tell which results were live reads.
                    name=tool_name or None,
                )
            )

        return out
