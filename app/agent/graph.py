"""Conversation graph (LangGraph). Runs on every message she sends.

    normalise -> commands -> extract -> safety -> agent <-> tools -> policy -> send
                    |                      |
                    +---- (command) -------+--> send      (normalise can also go to send)

- Every node is a plain function (state, config) -> dict, so it can run without
  LangGraph if needed.
- Memory: SQLite checkpointer in its own file; thread_id = her phone number.
- `handle_incoming` is the entry point. Inbound endpoints acknowledge first and
  run it as a background task; the reply leaves through Channel.send().
"""

import logging
import sqlite3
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
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from sqlmodel import Session, select

from app.agent import replies
from app.agent.commands import handle_command, parse_command
from app.agent.policy import check_reply
from app.agent.prompts import build_system_prompt
from app.agent.tools import TOOLS, verified_plan_json
from app.audit import audit
from app.channels import get_channel
from app.channels.base import IncomingMessage, OutgoingMessage
from app.config import get_settings
from app.db import get_engine
from app.llm import LLMUnavailable, get_chat_model, message_text
from app.models import Direction, Message, MessageKind, Mother
from app.pipelines.asr import ASRError, transcribe
from app.pipelines.extract import extract_observations, save_observations

log = logging.getLogger(__name__)

MAX_AGENT_STEPS = 5  # model calls per turn (tool loops included)
HISTORY_MESSAGES = 20  # memory sent to the model each turn


class ConversationState(TypedDict, total=False):
    # Persisted across turns (conversation memory)
    messages: Annotated[list[AnyMessage], add_messages]
    # Per turn (every key is reset in the input of each turn)
    mother_id: int
    message_id: int | None
    text: str
    media_path: str | None  # her voice note, if any; deleted after the turn
    observations: list[dict[str, Any]]
    extraction_failed: bool
    agent_steps: int
    reply: str | None
    reply_kind: str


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
        reply = handle_command(session, mother, command)
        session.commit()
    return {"reply": reply, "reply_kind": MessageKind.command.value}


def extract(state: ConversationState, config: RunnableConfig) -> dict[str, Any]:
    started = time.monotonic()
    try:
        found = extract_observations(state["text"])
        log.info("extract: %d observation(s) in %.1fs", len(found), time.monotonic() - started)
    except LLMUnavailable:
        log.warning("extract: failed after %.1fs", time.monotonic() - started)
        # Phase 5: the keyword backup turns a failed extraction into UNCLEAR, never "nothing".
        return {"observations": [], "extraction_failed": True}
    with Session(get_engine()) as session:
        save_observations(
            session,
            mother_id=state["mother_id"],
            message_id=state.get("message_id"),
            observations=found,
        )
        session.commit()
    return {"observations": [o.model_dump() for o in found], "extraction_failed": False}


def safety(state: ConversationState, config: RunnableConfig) -> dict[str, Any]:
    # Phase 5: fixed rules + keyword backup set EMERGENCY / URGENT / MONITOR / UNCLEAR.
    # EMERGENCY/URGENT send the fixed safety reply + alerts and end the turn;
    # UNCLEAR asks one clarifying question. Until then, everything goes to the agent.
    return {}


def agent(state: ConversationState, config: RunnableConfig) -> dict[str, Any]:
    with Session(get_engine()) as session:
        mother = session.get(Mother, state["mother_id"])
        assert mother is not None
        logged = [
            f"{o['symptom']} ({o['subject']}{', negated' if o['negated'] else ''})"
            for o in state.get("observations", [])
        ]
        system = build_system_prompt(mother, logged, verified_plan_json(session, mother.id))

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
    last = state["messages"][-1]
    text = message_text(last)
    broken = check_reply(text) if text else ["empty_reply"]
    if not broken:
        return {"reply": text, "reply_kind": MessageKind.reply.value}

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


def send(state: ConversationState, config: RunnableConfig) -> dict[str, Any]:
    conf = config["configurable"]
    reply = state.get("reply") or replies.AGENT_UNAVAILABLE
    get_channel(conf["channel"]).send(
        OutgoingMessage(
            phone=conf["thread_id"],
            mother_id=state["mother_id"],
            text=reply,
            kind=MessageKind(state.get("reply_kind", MessageKind.reply.value)),
        )
    )
    # Keep memory complete: replies that did not come from the agent are added here.
    last = state["messages"][-1] if state.get("messages") else None
    if isinstance(last, AIMessage) and message_text(last) == reply:
        return {}
    return {"messages": [AIMessage(content=reply)]}


# ---------------------------------------------------------------- routing


def _after_normalise(state: ConversationState) -> Literal["send", "commands"]:
    return "send" if state.get("reply") else "commands"


def _after_commands(state: ConversationState) -> Literal["send", "extract"]:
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
    g.add_node("extract", extract)
    g.add_node("safety", safety)
    g.add_node("agent", agent)
    g.add_node("tools", ToolNode(TOOLS))
    g.add_node("policy", policy)
    g.add_node("send", send)

    g.add_edge(START, "normalise")
    g.add_conditional_edges("normalise", _after_normalise)
    g.add_conditional_edges("commands", _after_commands)
    g.add_edge("extract", "safety")
    g.add_conditional_edges("safety", _after_safety)
    g.add_conditional_edges("agent", _after_agent)
    g.add_edge("tools", "agent")
    g.add_edge("policy", "send")
    g.add_edge("send", END)
    return g.compile(checkpointer=checkpointer)


@lru_cache
def get_graph() -> CompiledStateGraph:
    conn = sqlite3.connect(get_settings().memory_db_path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    return build_graph(SqliteSaver(conn))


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
                session.add(mother)
            session.commit()
            mother_id, message_id = (mother.id if mother else None), inbound.id

        if mother_id is None:
            # Onboarding for new numbers arrives in Phase 6.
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
            "agent_steps": 0,
            "reply": None,
            "reply_kind": MessageKind.reply.value,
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
