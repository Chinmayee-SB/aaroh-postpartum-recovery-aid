"""Conversation graph (LangGraph). Runs on every message she sends.

    normalise -> commands -> answers -> extract -> safety -> agent <-> tools -> policy -> send
                    |           |                    |
                    +-(command)-+-(setup/check-in)---+--> send   (normalise can also go to send)

- answers: her reply to an onboarding question ("YES", "2", "Ravi 98450 12345") or
  to a check-in ("1" / "good"), read by code (app/agent/onboarding.py). Anything
  else goes on to extraction and safety, so a danger sign is never swallowed.

- safety: fixed rules (app/safety) decide the level. EMERGENCY / URGENT / baby /
  UNCLEAR send a fixed reply and end the turn; the model never sets the level.

- Every node is a plain function (state, config) -> dict, so it can run without
  LangGraph if needed.
- Memory: SQLite checkpointer in its own file; thread_id = her phone number.
- `handle_incoming` is the entry point. Inbound endpoints acknowledge first and
  run it as a background task; the reply leaves through Channel.send().
"""

import logging
import threading
import time
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    trim_messages,
)
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from sqlmodel import Session, select

from app.agent import replies
from app.agent.commands import handle_command, parse_command
from app.agent.memory import get_checkpointer
from app.agent.onboarding import handle_answer, pending_question
from app.agent.policy import check_reply
from app.agent.prompts import build_system_prompt
from app.agent.tools import TOOLS, verified_plan_json
from app.audit import audit
from app.channels import get_channel
from app.channels.base import IncomingMessage, OutgoingMessage
from app.db import get_engine
from app.llm import LLMUnavailable, get_chat_model, message_text
from app.models import Direction, Message, MessageKind, Mother
from app.pipelines.asr import ASRError, transcribe
from app.pipelines.extract import extract_observations, save_observations
from app.safety.actions import SafetyOutcome, act
from app.safety.redflags import NOTIFY_LEVELS, assess, rulebook

log = logging.getLogger(__name__)

MAX_AGENT_STEPS = 5  # model calls per turn (tool loops included)
HISTORY_MESSAGES = 20  # memory sent to the model each turn


class ConversationState(TypedDict, total=False):
    # Persisted across turns (conversation memory). Never put these in a turn's input.
    messages: Annotated[list[AnyMessage], add_messages]
    pending_ask: str | None  # clarifying topic we asked about last turn
    # Per turn (every key is reset in the input of each turn)
    mother_id: int
    message_id: int | None
    text: str
    media_path: str | None  # her voice note, if any; deleted after the turn
    observations: list[dict[str, Any]]
    extraction_failed: bool
    safety_level: str | None
    agent_steps: int
    reply: str | None
    reply_kind: str
    reply_document: str | None  # a PDF to attach (REPORT, SHARE)
    reply_suffix: str | None  # fixed lines from the safety rules, added under any reply (helpline)
    reply_audio: str | None  # a fixed voice note sent after the reply (calm note for low mood)


# ---------------------------------------------------------------- nodes


def normalise(state: ConversationState, config: RunnableConfig) -> dict[str, Any]:
    """Voice note -> text. Afterwards a voice note is handled exactly like typed text."""
    typed = (state.get("text") or "").strip()
    if not state.get("media_path"):
        return {"text": typed}

    with Session(get_engine()) as session:
        mother = session.get(Mother, state["mother_id"])
        assert mother is not None
        try:
            result = transcribe(Path(state["media_path"]), language=mother.language)
        except ASRError as exc:
            log.warning("normalise: voice note not transcribed: %s", exc)
            audit(session, actor="system", action="asr.failed", mother_id=mother.id,
                  detail={"error": str(exc)[:300]})  # fmt: skip
            session.commit()
            return {"reply": replies.VOICE_FAILED, "reply_kind": MessageKind.reply.value}

        text = f"{typed}\n{result.text}" if typed else result.text
        inbound = session.get(Message, state.get("message_id"))
        if inbound is not None:
            inbound.body = text  # the simulator and dashboard show what she said
            session.add(inbound)
        audit(
            session,
            actor="system",
            action="asr.transcribed",
            mother_id=mother.id,
            detail={"provider": result.provider, "language": result.language,
                    "seconds": round(result.seconds, 1), "chars": len(result.text)},
        )  # fmt: skip
        session.commit()

    # Replace the "[voice note]" placeholder in memory with her words (same message id).
    placeholder = state["messages"][-1]
    return {"text": text, "messages": [HumanMessage(content=text, id=placeholder.id)]}


def commands(state: ConversationState, config: RunnableConfig) -> dict[str, Any]:
    command = parse_command(state.get("text"))
    if command is None:
        return {}
    with Session(get_engine()) as session:
        mother = session.get(Mother, state["mother_id"])
        assert mother is not None
        result = handle_command(session, mother, command)
        session.commit()
    return {
        "reply": result.text,
        "reply_kind": MessageKind.command.value,
        "reply_document": str(result.document) if result.document else None,
    }


def answers(state: ConversationState, config: RunnableConfig) -> dict[str, Any]:
    with Session(get_engine()) as session:
        mother = session.get(Mother, state["mother_id"])
        assert mother is not None
        answer = handle_answer(session, mother, state.get("text"))
        session.commit()
    if answer is None:
        return {}
    return {
        "reply": answer.text,
        "reply_kind": MessageKind.reply.value,
        "reply_document": str(answer.document) if answer.document else None,
    }


def extract(state: ConversationState, config: RunnableConfig) -> dict[str, Any]:
    started = time.monotonic()
    pending = state.get("pending_ask")
    context = rulebook().clarify[pending]["en"] if pending in rulebook().clarify else None
    try:
        found = extract_observations(state["text"], context=context)
        log.info("extract: %d observation(s) in %.1fs", len(found), time.monotonic() - started)
    except LLMUnavailable:
        log.warning("extract: failed after %.1fs", time.monotonic() - started)
        # Phase 5: the keyword backup turns a failed extraction into UNCLEAR, never "nothing".
        return {"observations": [], "extraction_failed": True}
    with Session(get_engine()) as session:
        rows = save_observations(
            session,
            mother_id=state["mother_id"],
            message_id=state.get("message_id"),
            observations=found,
        )
        session.commit()
        saved = [{**o.model_dump(), "id": row.id} for o, row in zip(found, rows, strict=True)]
    return {"observations": saved, "extraction_failed": False}


def safety(state: ConversationState, config: RunnableConfig) -> dict[str, Any]:
    """Fixed rules + keyword backup. Runs for every non-command message, whatever her
    status: a safety reply always goes out, even when she has paused messages."""
    assessment = assess(
        state.get("observations", []),
        state.get("text", ""),
        extraction_failed=state.get("extraction_failed", False),
        pending_ask=state.get("pending_ask"),
    )
    outcome: SafetyOutcome = act(
        assessment,
        mother_id=state["mother_id"],
        message_id=state.get("message_id"),
        channel=config["configurable"]["channel"],
    )
    update: dict[str, Any] = {"safety_level": assessment.level, "pending_ask": outcome.pending_ask,
                              "reply_suffix": outcome.suffix,
                              "reply_audio": str(outcome.audio) if outcome.audio else None}  # fmt: skip
    if outcome.reply:
        update.update(reply=outcome.reply, reply_kind=MessageKind.safety.value)
    return update


def agent(state: ConversationState, config: RunnableConfig) -> dict[str, Any]:
    with Session(get_engine()) as session:
        mother = session.get(Mother, state["mother_id"])
        assert mother is not None
        logged = [
            f"{o['symptom']} ({o['subject']}{', negated' if o['negated'] else ''})"
            for o in state.get("observations", [])
        ]
        system = build_system_prompt(mother, logged, verified_plan_json(session, mother.id), state.get("reply_suffix"))

    history = trim_messages(
        state["messages"],
        strategy="last",
        token_counter=len,  # count messages, not tokens
        max_tokens=HISTORY_MESSAGES,
        start_on="human",
        include_system=False,
    )
    started = time.monotonic()
    try:
        llm = get_chat_model(temperature=0.0).bind_tools(TOOLS)
        response = llm.invoke([SystemMessage(system), *history])
        log.info(
            "agent: step %d in %.1fs, tool calls: %s",
            state.get("agent_steps", 0) + 1,
            time.monotonic() - started,
            [c["name"] for c in getattr(response, "tool_calls", [])] or "none",
        )
    except Exception as exc:  # LLMUnavailable, network, quota
        log.warning("agent: failed after %.1fs: %s", time.monotonic() - started, type(exc).__name__)
        return {"reply": replies.AGENT_UNAVAILABLE, "reply_kind": MessageKind.reply.value}
    return {"messages": [response], "agent_steps": state.get("agent_steps", 0) + 1}


def policy(state: ConversationState, config: RunnableConfig) -> dict[str, Any]:
    safety_reply = _agent_safety_reply(state)
    if safety_reply:  # a symptom the agent logged fired a rule: the fixed reply wins
        return {
            "messages": [AIMessage(content=safety_reply, id=state["messages"][-1].id)],
            "reply": safety_reply,
            "reply_kind": MessageKind.safety.value,
        }
    last = state["messages"][-1]
    text = message_text(last)
    broken = check_reply(text) if text else ["empty_reply"]
    if not broken:
        reply = _with_pending_question(state, text)
        update: dict[str, Any] = {"reply": reply, "reply_kind": MessageKind.reply.value}
        if reply != text:  # keep memory equal to what she received
            update["messages"] = [AIMessage(content=reply, id=last.id)]
        return update

    with Session(get_engine()) as session:
        audit(
            session,
            actor="system",
            action="policy.blocked",
            mother_id=state["mother_id"],
            detail={"rules": broken, "blocked_text": text},
        )
        session.commit()
    # Overwrite the blocked AI message in memory, so the model never sees it as said.
    return {
        "messages": [AIMessage(content=replies.POLICY_FALLBACK, id=last.id)],
        "reply": replies.POLICY_FALLBACK,
        "reply_kind": MessageKind.reply.value,
    }


def _with_pending_question(state: ConversationState, text: str) -> str:
    """She was asked something (setup step, SHARE choice) and wrote about something
    else: after the answer, repeat the question (added by code, never reworded)."""
    with Session(get_engine()) as session:
        mother = session.get(Mother, state["mother_id"])
        question = pending_question(session, mother) if mother else None
    return f"{text}\n\n{question}" if question else text


def _agent_safety_reply(state: ConversationState) -> str | None:
    """If log_observations (agent) fired an URGENT/EMERGENCY rule this turn, its fixed
    reply was stored on the tool's audit entry; send that instead of the agent's words."""
    from app.models import AuditLog  # local: keeps the import list short

    message_id = state.get("message_id")
    if message_id is None:
        return None
    with Session(get_engine()) as session:
        entries = session.exec(
            select(AuditLog).where(
                AuditLog.mother_id == state["mother_id"], AuditLog.action == "tool.log_observations.safety"
            )
        ).all()
    for entry in reversed(entries):
        detail = entry.detail or {}
        if detail.get("message_id") == message_id and detail.get("level") in NOTIFY_LEVELS:
            return str(detail["reply"])
    return None


def send(state: ConversationState, config: RunnableConfig) -> dict[str, Any]:
    conf = config["configurable"]
    answer = state.get("reply") or replies.AGENT_UNAVAILABLE
    suffix = state.get("reply_suffix")
    reply = f"{answer}\n\n{suffix}" if suffix and suffix not in answer else answer
    document = state.get("reply_document")
    get_channel(conf["channel"]).send(
        OutgoingMessage(
            phone=conf["thread_id"],
            mother_id=state["mother_id"],
            text=reply,
            kind=MessageKind(state.get("reply_kind", MessageKind.reply.value)),
            document=Path(document) if document else None,
        )
    )
    if state.get("reply_audio"):
        get_channel(conf["channel"]).send(
            OutgoingMessage(phone=conf["thread_id"], mother_id=state["mother_id"], text="",
                            kind=MessageKind.reply, audio=Path(state["reply_audio"]))  # fmt: skip
        )
    # Keep memory complete: replies that did not come from the agent are added here.
    last = state["messages"][-1] if state.get("messages") else None
    if isinstance(last, AIMessage) and message_text(last) == reply:
        return {}
    if isinstance(last, AIMessage) and message_text(last) == answer:  # same answer, plus the fixed lines
        return {"messages": [AIMessage(content=reply, id=last.id)]}
    return {"messages": [AIMessage(content=reply)]}


# ---------------------------------------------------------------- routing


def _after_normalise(state: ConversationState) -> Literal["send", "commands"]:
    return "send" if state.get("reply") else "commands"


def _after_commands(state: ConversationState) -> Literal["send", "answers"]:
    return "send" if state.get("reply") else "answers"


def _after_answers(state: ConversationState) -> Literal["send", "extract"]:
    return "send" if state.get("reply") else "extract"


def _after_safety(state: ConversationState) -> Literal["send", "agent"]:
    return "send" if state.get("reply") else "agent"


def _after_agent(state: ConversationState) -> Literal["send", "tools", "policy"]:
    if state.get("reply"):  # agent failed; fixed fallback reply already set
        return "send"
    last = state["messages"][-1]
    if getattr(last, "tool_calls", None) and state.get("agent_steps", 0) < MAX_AGENT_STEPS:
        return "tools"
    return "policy"


def build_graph(checkpointer: Any = None) -> CompiledStateGraph:
    g = StateGraph(ConversationState)
    g.add_node("normalise", normalise)
    g.add_node("commands", commands)
    g.add_node("answers", answers)
    g.add_node("extract", extract)
    g.add_node("safety", safety)
    g.add_node("agent", agent)
    g.add_node("tools", ToolNode(TOOLS))
    g.add_node("policy", policy)
    g.add_node("send", send)

    g.add_edge(START, "normalise")
    g.add_conditional_edges("normalise", _after_normalise)
    g.add_conditional_edges("commands", _after_commands)
    g.add_conditional_edges("answers", _after_answers)
    g.add_edge("extract", "safety")
    g.add_conditional_edges("safety", _after_safety)
    g.add_conditional_edges("agent", _after_agent)
    g.add_edge("tools", "agent")
    g.add_edge("policy", "send")
    g.add_edge("send", END)
    return g.compile(checkpointer=checkpointer)


@lru_cache
def get_graph() -> CompiledStateGraph:
    return build_graph(get_checkpointer())


# ---------------------------------------------------------------- entry point

_phone_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)


def handle_incoming(msg: IncomingMessage) -> None:
    channel = get_channel(msg.channel)
    try:
        with Session(get_engine()) as session:
            mother = session.exec(select(Mother).where(Mother.phone == msg.phone)).first()
            inbound = Message(
                mother_id=mother.id if mother else None,
                phone=msg.phone,
                direction=Direction.inbound,
                channel=msg.channel,
                kind=MessageKind.inbound,
                body=msg.text or "",
                media_type=msg.media_type,
                external_id=msg.external_id,
                created_at=msg.received_at,
            )
            session.add(inbound)
            if mother:
                mother.last_inbound_at = msg.received_at
                mother.channel = msg.channel  # proactive messages go where she last wrote from
                session.add(mother)
            session.commit()
            mother_id, message_id = (mother.id if mother else None), inbound.id

        if mother_id is None:
            # Numbers are registered by a health worker from discharge papers.
            channel.send(
                OutgoingMessage(phone=msg.phone, text=replies.NOT_REGISTERED, kind=MessageKind.system)
            )
            return

        turn: ConversationState = {
            "messages": [HumanMessage(content=msg.text or "[voice note]", id=f"in-{message_id}")],
            "mother_id": mother_id,
            "message_id": message_id,
            "text": msg.text or "",
            "media_path": str(msg.media_path) if msg.media_path else None,
            "observations": [],
            "extraction_failed": False,
            "safety_level": None,
            "agent_steps": 0,
            "reply": None,
            "reply_kind": MessageKind.reply.value,
            "reply_document": None,
            "reply_suffix": None,
            "reply_audio": None,
        }
        config: RunnableConfig = {
            "configurable": {
                "thread_id": msg.phone,
                "mother_id": mother_id,
                "message_id": message_id,
                "channel": msg.channel,
            }
        }
        with _phone_locks[msg.phone]:  # one turn at a time per mother
            try:
                get_graph().invoke(turn, config)
            except Exception:
                log.exception("Conversation graph failed")
                channel.send(
                    OutgoingMessage(
                        phone=msg.phone, mother_id=mother_id, text=replies.AGENT_UNAVAILABLE
                    )
                )
    finally:
        # Never keep audio: delete it whether or not handling succeeded.
        if msg.media_path is not None:
            msg.media_path.unlink(missing_ok=True)
