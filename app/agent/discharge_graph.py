"""Discharge graph (LangGraph). Runs once per set of discharge papers.

    read --(read ok)--> review [interrupt] --approve--> approve -> consent -> END
      |                            |
      +--(Gemini failed)--> END    +--reject--> reject -> END

- `read`: Gemini reads the photos into a draft plan; code flags doubtful fields.
- `review`: `interrupt()` pauses the graph (state saved in the checkpointer) until a
  health worker approves or rejects the plan on the dashboard. A server restart
  does not lose the pause.
- `approve`: the edited plan becomes `verified`; medicines and appointments are
  created; the photos are deleted (kept only until verification).
- `consent`: the first message to the mother. Nothing reaches her before this.

Thread id: "discharge-<plan id>". Nodes are plain functions (state, config).
"""

import logging
import threading
from datetime import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt
from pydantic import ValidationError
from sqlmodel import Session

from app.agent import replies
from app.agent.context import today_local
from app.agent.memory import get_checkpointer
from app.audit import audit
from app.channels import get_channel
from app.channels.base import OutgoingMessage
from app.config import get_settings
from app.db import get_engine
from app.llm import LLMUnavailable
from app.models import (
    Appointment,
    CarePlan,
    DeliveryType,
    Medication,
    MessageKind,
    Mother,
    PlanStatus,
    utcnow,
)
from app.pipelines.discharge import PlanDraft, build_draft, read_papers

log = logging.getLogger(__name__)


class DischargeState(TypedDict, total=False):
    plan_id: int
    outcome: Literal["read", "read_failed", "approved", "rejected"]
    decision: dict[str, Any]


def _delete_photos(plan: CarePlan) -> None:
    """Discharge photos are kept only until the plan is verified or rejected."""
    for photo in plan.source_photos:
        Path(photo).unlink(missing_ok=True)
    plan.source_photos = []


def friendly_error(exc: Exception) -> str:
    """What the health worker sees when reading fails. No raw API payloads."""
    text = str(exc)
    if "503" in text or "UNAVAILABLE" in text:
        return "Gemini is busy right now (503). Try again in a minute."
    if "429" in text or "RESOURCE_EXHAUSTED" in text:
        return "Gemini's free-tier limit was reached (429). Try again later."
    if "timeout" in text.lower() or "DEADLINE" in text:
        return "Gemini took too long to answer. Try again."
    if "GEMINI_API_KEY" in text:
        return "Gemini is not configured (no API key in .env)."
    return "Gemini could not read the papers. Try again, or upload clearer photos."


def _was_edited(draft: dict[str, Any] | None, final: PlanDraft) -> bool:
    """Did the health worker change anything Gemini read? (For the audit and the eval.)"""
    if not draft:
        return True
    try:
        original = PlanDraft.model_validate(draft)
    except ValidationError:  # the draft had gaps the reviewer had to fill
        return True
    return original.model_dump(mode="json") != final.model_dump(mode="json")


# ---------------------------------------------------------------- nodes


def read(state: DischargeState, config: RunnableConfig) -> dict[str, Any]:
    with Session(get_engine()) as session:
        plan = session.get(CarePlan, state["plan_id"])
        assert plan is not None
        mother = session.get(Mother, plan.mother_id)
        assert mother is not None
        try:
            reading, model_used = read_papers([Path(p) for p in plan.source_photos])
        except LLMUnavailable as exc:
            log.warning("discharge: reading plan %s failed: %s", plan.id, exc)
            plan.extraction = {"error": friendly_error(exc)}
            session.add(plan)
            audit(session, actor="system", action="discharge.read_failed", mother_id=mother.id,
                  detail={"plan_id": plan.id, "error": str(exc)[:200]})  # fmt: skip
            session.commit()
            return {"outcome": "read_failed"}

        draft, uncertain = build_draft(reading, registered_name=mother.name, today=today_local())
        plan.extraction = {
            "reading": reading.model_dump(mode="json"),  # raw, for the eval and the audit trail
            "draft": draft,
            "uncertain": uncertain,
            "model": model_used,
        }
        plan.uncertain_fields = list(uncertain)
        session.add(plan)
        audit(
            session,
            actor="system",
            action="discharge.read",
            mother_id=mother.id,
            detail={"plan_id": plan.id, "medicines": len(draft["medications"]),
                    "follow_ups": len(draft["appointments"]), "uncertain": len(uncertain)},
        )  # fmt: skip
        session.commit()
    return {"outcome": "read"}


def review(state: DischargeState, config: RunnableConfig) -> dict[str, Any]:
    # Pauses here. The dashboard resumes with Command(resume={"action": ..., ...}).
    decision = interrupt({"plan_id": state["plan_id"], "waiting_for": "health worker review"})
    return {"decision": decision}


def approve(state: DischargeState, config: RunnableConfig) -> dict[str, Any]:
    decision = state["decision"]
    final = PlanDraft.model_validate(decision["plan"])  # validated again, never trusted blindly
    verified_by = decision["verified_by"].strip()

    with Session(get_engine()) as session:
        plan = session.get(CarePlan, state["plan_id"])
        assert plan is not None and plan.status == PlanStatus.draft
        mother = session.get(Mother, plan.mother_id)
        assert mother is not None
        d = final.delivery

        mother.name = final.mother_name
        mother.delivery_date = d.date
        mother.delivery_type = DeliveryType(d.type)
        mother.delivery_hospital = d.hospital
        mother.baby_birth_weight_g = d.baby_birth_weight_g
        mother.updated_at = utcnow()
        session.add(mother)

        plan.delivery = {
            "date": d.date.isoformat(),
            "type": d.type_text or d.type.replace("_", "-"),
            "indication": d.indication,
            "discharge_date": d.discharge_date.isoformat(),
            "baby": d.baby,
            "hospital": d.hospital,
        }
        plan.risk_factors = final.risk_factors
        plan.instructions = final.instructions
        plan.warning_signs = final.warning_signs
        plan.status = PlanStatus.verified
        plan.verified_by = verified_by
        plan.verified_at = utcnow()
        extraction = dict(plan.extraction or {})
        edited = _was_edited(extraction.get("draft"), final)
        extraction["approved"] = final.model_dump(mode="json")
        plan.extraction = extraction
        _delete_photos(plan)
        session.add(plan)
        assert plan.id is not None and mother.id is not None

        for med in final.medications:
            session.add(Medication(mother_id=mother.id, care_plan_id=plan.id, **med.model_dump()))
        for appt in final.appointments:
            session.add(Appointment(
                mother_id=mother.id, care_plan_id=plan.id, title=appt.title, kind=appt.kind,
                scheduled_date=appt.date, location=appt.location, notes=appt.notes,
                scheduled_time=time.fromisoformat(appt.time) if appt.time else None,
            ))  # fmt: skip

        audit(
            session,
            actor=f"health_worker:{verified_by}",
            action="plan.verified",
            mother_id=mother.id,
            detail={"plan_id": plan.id, "medicines": len(final.medications),
                    "follow_ups": len(final.appointments), "edited_by_reviewer": edited,
                    "flagged_fields": len(plan.uncertain_fields)},
        )  # fmt: skip
        session.commit()
    return {"outcome": "approved"}


def consent(state: DischargeState, config: RunnableConfig) -> dict[str, Any]:
    with Session(get_engine()) as session:
        plan = session.get(CarePlan, state["plan_id"])
        assert plan is not None and plan.status == PlanStatus.verified  # never before verification
        mother = session.get(Mother, plan.mother_id)
        assert mother is not None
        text = replies.consent_request(mother.name, plan.delivery.get("hospital"))
        audit(session, actor="system", action="consent.requested", mother_id=mother.id,
              detail={"plan_id": plan.id, "wording_version": "v1"})  # fmt: skip
        session.commit()
        phone, mother_id = mother.phone, mother.id

    channel = config.get("configurable", {}).get("channel") or get_settings().default_channel
    get_channel(channel).send(
        OutgoingMessage(phone=phone, mother_id=mother_id, text=text,
                        kind=MessageKind.consent, service_initiated=True)  # fmt: skip
    )
    return {}


def reject(state: DischargeState, config: RunnableConfig) -> dict[str, Any]:
    decision = state["decision"]
    with Session(get_engine()) as session:
        plan = session.get(CarePlan, state["plan_id"])
        assert plan is not None and plan.status == PlanStatus.draft
        plan.status = PlanStatus.rejected
        _delete_photos(plan)
        session.add(plan)
        audit(
            session,
            actor=f"health_worker:{decision.get('verified_by', '').strip() or 'unknown'}",
            action="plan.rejected",
            mother_id=plan.mother_id,
            detail={"plan_id": plan.id, "reason": (decision.get("reason") or "")[:300]},
        )
        session.commit()
    return {"outcome": "rejected"}


# ---------------------------------------------------------------- routing


def _after_read(state: DischargeState) -> Literal["review", "__end__"]:
    return "review" if state.get("outcome") == "read" else END


def _after_review(state: DischargeState) -> Literal["approve", "reject"]:
    return "approve" if state["decision"].get("action") == "approve" else "reject"


def build_discharge_graph(checkpointer: Any = None) -> CompiledStateGraph:
    g = StateGraph(DischargeState)
    g.add_node("read", read)
    g.add_node("review", review)
    g.add_node("approve", approve)
    g.add_node("consent", consent)
    g.add_node("reject", reject)
    g.add_edge(START, "read")
    g.add_conditional_edges("read", _after_read)
    g.add_conditional_edges("review", _after_review)
    g.add_edge("approve", "consent")
    g.add_edge("consent", END)
    g.add_edge("reject", END)
    return g.compile(checkpointer=checkpointer)


@lru_cache
def get_discharge_graph() -> CompiledStateGraph:
    return build_discharge_graph(get_checkpointer())


# ---------------------------------------------------------------- entry points

_lock = threading.Lock()  # one decision at a time (double clicks, two tabs)


def _config(plan_id: int, channel: str | None = None) -> RunnableConfig:
    return {"configurable": {"thread_id": f"discharge-{plan_id}", "channel": channel}}


def start_reading(plan_id: int) -> None:
    """Run (or re-run after a failure) up to the review pause. Slow: one Gemini vision call."""
    get_discharge_graph().invoke({"plan_id": plan_id}, _config(plan_id))


def waiting_for_review(plan_id: int) -> bool:
    snapshot = get_discharge_graph().get_state(_config(plan_id))
    return "review" in snapshot.next


def decide(plan_id: int, decision: dict[str, Any], channel: str | None = None) -> str:
    """Resume the paused graph with the health worker's decision. Returns the outcome."""
    with _lock:
        if not waiting_for_review(plan_id):
            raise ValueError("This plan is not waiting for review.")
        result = get_discharge_graph().invoke(Command(resume=decision), _config(plan_id, channel))
    return str(result.get("outcome"))
