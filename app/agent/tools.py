"""Agent tools.

- The mother is taken from the run config (`configurable.mother_id`), never from
  model arguments, so the model cannot read another mother's data.
- Plan questions are answered only from a VERIFIED care plan.
- Every call is written to audit_log.

Tools: get_care_plan, get_medications, get_appointments, get_timeline,
log_observations, add_question_for_doctor, update_preferences,
flag_for_health_worker, ask_clarification, generate_report, manage_sharing.
manage_sharing never shares by itself: it asks her, and code reads her answer.
"""

import json
import logging
import re
from datetime import time, timedelta
from typing import Any, Literal

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from app.agent import replies
from app.agent.context import days_since_delivery, time_slot, today_local
from app.audit import audit
from app.db import get_engine
from app.safety.actions import act
from app.safety.actions import flag_for_health_worker as flag_actions
from app.safety.redflags import assess, symptom_codes
from app.models import (
    AlertLevel,
    Appointment,
    CarePlan,
    DoctorQuestion,
    Medication,
    Message,
    MessageKind,
    Mother,
    Observation,
    PlanStatus,
    Subject,
    utcnow,
)

log = logging.getLogger(__name__)

NO_VERIFIED_PLAN = (
    "She has no verified care plan yet. Do not answer plan questions; "
    "offer to note the question for her doctor."
)


# ---------------------------------------------------------------- helpers


# Names of conditions. The model's note to the health worker says what she said, never what
# she might have: Aaroh does not diagnose, not even on the dashboard or in her report.
CONDITION_WORDS = re.compile(
    r"depress|\bppd\b|psychos|anxiety disorder|baby blues|infect|sepsis|septic|mastitis|eclampsia|"
    r"hypertensi|ha?emorrhag|anaemi|anemi|thrombo|\bdvt\b|embolism|diabet|endometritis|diagnos",
    re.IGNORECASE,
)


def plain_reason(reason: str, her_words: str | None = None) -> str:
    """The flag reason without condition names: drop a "(... depression)" aside; if a name
    is still left, use a fixed sentence with her own words instead."""
    reason = " ".join(reason.split())
    if not CONDITION_WORDS.search(reason):
        return reason
    kept = re.sub(r"\s*\([^)]*\)", "", reason).strip()
    if kept and not CONDITION_WORDS.search(kept):
        return kept
    words = " ".join((her_words or "").split())[:200]
    return "Aaroh flagged her message for a follow-up." + (f' Her words: "{words}"' if words else "")


def _ids(config: RunnableConfig) -> tuple[int, int | None]:
    conf = config.get("configurable", {})
    mother_id = conf.get("mother_id")
    if mother_id is None:
        raise ValueError("mother_id missing from run config")
    return int(mother_id), conf.get("message_id")


def _audit_tool(session: Session, mother_id: int, name: str, args: dict[str, Any]) -> None:
    audit(session, actor="agent", action=f"tool.{name}", mother_id=mother_id, detail=args)


def _verified_plan(session: Session, mother_id: int) -> CarePlan | None:
    return session.exec(
        select(CarePlan)
        .where(CarePlan.mother_id == mother_id, CarePlan.status == PlanStatus.verified)
        .order_by(col(CarePlan.verified_at).desc())
    ).first()


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


# ---------------------------------------------------------------- plan data
# Plain functions shared by the read tools and the agent prompt (prompts.py).
# Each returns None when she has no verified plan.


def care_plan_data(session: Session, mother_id: int) -> dict[str, Any] | None:
    plan = _verified_plan(session, mother_id)
    mother = session.get(Mother, mother_id)
    if plan is None or mother is None:
        return None
    return {
        "delivery": plan.delivery,
        "days_since_delivery": days_since_delivery(mother),
        "risk_factors": plan.risk_factors,
        "instructions": plan.instructions,
        "warning_signs": plan.warning_signs,
        "verified_by": plan.verified_by,
    }


def medications_data(session: Session, mother_id: int) -> dict[str, Any] | None:
    plan = _verified_plan(session, mother_id)
    if plan is None:
        return None
    today = today_local()
    meds = session.exec(
        select(Medication).where(
            Medication.care_plan_id == plan.id, col(Medication.active).is_(True)
        )
    ).all()
    return {
        "today": today.isoformat(),
        "medications": [
            {
                "name": m.name,
                "dose": m.dose,
                "purpose": m.purpose,
                "times": [{"time": t, "slot": time_slot(t)} for t in m.times],
                "instructions": m.instructions,
                "start_date": m.start_date,
                "end_date": m.end_date,
                "course_running_today": (m.start_date is None or m.start_date <= today)
                and (m.end_date is None or today <= m.end_date),
            }
            for m in meds
        ],
    }


def appointments_data(session: Session, mother_id: int) -> dict[str, Any] | None:
    if _verified_plan(session, mother_id) is None:
        return None
    today = today_local()
    appts = session.exec(
        select(Appointment)
        .where(Appointment.mother_id == mother_id)
        .order_by(col(Appointment.scheduled_date))
    ).all()
    return {
        "today": today.isoformat(),
        "appointments": [
            {
                "title": a.title,
                "date": a.scheduled_date,
                "time": a.scheduled_time.strftime("%H:%M") if a.scheduled_time else None,
                "location": a.location,
                "status": a.status.value,
                "days_from_today": (a.scheduled_date - today).days,
            }
            for a in appts
        ],
    }


def verified_plan_json(session: Session, mother_id: int) -> str | None:
    """Her whole verified plan as JSON for the agent prompt, or None."""
    plan = care_plan_data(session, mother_id)
    if plan is None:
        return None
    return _json(
        {
            "care_plan": plan,
            **(medications_data(session, mother_id) or {}),
            **(appointments_data(session, mother_id) or {}),
        }
    )


# ---------------------------------------------------------------- read tools


def _read_tool(config: RunnableConfig, name: str, fn: Any) -> str:
    mother_id, _ = _ids(config)
    with Session(get_engine()) as session:
        _audit_tool(session, mother_id, name, {})
        session.commit()
        data = fn(session, mother_id)
        return NO_VERIFIED_PLAN if data is None else _json(data)


@tool
def get_care_plan(config: RunnableConfig) -> str:
    """Get her verified care plan: delivery details, risk factors, home-care
    instructions and the warning signs her hospital listed."""
    return _read_tool(config, "get_care_plan", care_plan_data)


@tool
def get_medications(config: RunnableConfig) -> str:
    """Get the medicines in her verified plan: name, dose, the times to take them
    (with morning/afternoon/night), instructions, and whether the course is
    running today."""
    return _read_tool(config, "get_medications", medications_data)


@tool
def get_appointments(config: RunnableConfig) -> str:
    """Get her follow-up appointments from the verified plan, with dates, times,
    place, and how many days away each one is."""
    return _read_tool(config, "get_appointments", appointments_data)


@tool
def get_timeline(config: RunnableConfig, days: int = 7) -> str:
    """Get what she has reported recently (symptoms, mood, and so on) and the
    questions she has noted for her doctor.

    Args:
        days: How many days back to look (1 to 42).
    """
    mother_id, _ = _ids(config)
    days = max(1, min(days, 42))
    since = utcnow() - timedelta(days=days)
    with Session(get_engine()) as session:
        _audit_tool(session, mother_id, "get_timeline", {"days": days})
        session.commit()
        obs = session.exec(
            select(Observation)
            .where(Observation.mother_id == mother_id, Observation.created_at >= since)
            .order_by(col(Observation.created_at).desc())
        ).all()
        questions = session.exec(
            select(DoctorQuestion)
            .where(DoctorQuestion.mother_id == mother_id, DoctorQuestion.created_at >= since)
            .order_by(col(DoctorQuestion.created_at).desc())
        ).all()
        return _json(
            {
                "observations": [
                    {
                        "when": o.created_at,
                        "symptom": o.symptom,
                        "about": o.subject.value,
                        "negated": o.negated,
                        "severity": o.severity,
                        "her_words": o.quote,
                    }
                    for o in obs
                ],
                "questions_for_doctor": [q.question for q in questions],
            }
        )


# ---------------------------------------------------------------- write tools


class ObservationIn(BaseModel):
    symptom: str = Field(description="Short English label, e.g. 'stitch pain'")
    code: str = Field(default="other", description="Symptom code, same list as extraction; 'other' if none fits")
    subject: Literal["mother", "baby", "unclear"]
    negated: bool = False
    severity: Literal["mild", "moderate", "severe", "unknown"] = "unknown"
    quote: str = Field(description="Her exact words")


@tool
def log_observations(observations: list[ObservationIn], config: RunnableConfig) -> str:
    """Add something she reported to her timeline. Observations from her current
    message are ALREADY logged automatically; use this only for something that
    is not in the 'already logged' list. The safety rules check what you log.

    Args:
        observations: What she reported, one item per symptom.
    """
    mother_id, message_id = _ids(config)
    items = [o if isinstance(o, ObservationIn) else ObservationIn.model_validate(o) for o in observations]
    with Session(get_engine()) as session:
        _audit_tool(session, mother_id, "log_observations", {"observations": [o.model_dump() for o in items]})
        existing = {
            o.symptom.lower()
            for o in session.exec(
                select(Observation).where(
                    Observation.mother_id == mother_id, Observation.message_id == message_id
                )
            ).all()
        } if message_id is not None else set()
        added: list[tuple[ObservationIn, Observation]] = []
        for o in items:
            if o.symptom.lower() in existing:
                continue
            code = o.code if o.code in symptom_codes() else "other"
            row = Observation(mother_id=mother_id, message_id=message_id, symptom=o.symptom, code=code,
                              subject=Subject(o.subject), negated=o.negated, severity=o.severity,
                              quote=o.quote, source="agent")  # fmt: skip
            session.add(row)
            added.append((o, row))
        session.commit()
        logged = [{**o.model_dump(), "code": row.code, "id": row.id} for o, row in added]

    # The same fixed rules run on what the agent logs (never the model's judgement).
    level = None
    if logged:
        assessment = assess(logged, "")
        level = assessment.level
        if level not in (None, "monitor") or assessment.baby:
            outcome = act(assessment, mother_id=mother_id, message_id=message_id, offer_support=False,
                          channel=config.get("configurable", {}).get("channel", "simulator"))  # fmt: skip
            with Session(get_engine()) as session:
                audit(session, actor="agent", action="tool.log_observations.safety", mother_id=mother_id,
                      detail={"message_id": message_id, "level": level, "reply": outcome.reply})  # fmt: skip
                session.commit()
    result: dict[str, Any] = {"logged": [o["symptom"] for o in logged],
                              "skipped_already_logged": len(items) - len(logged)}  # fmt: skip
    if level in ("urgent", "emergency"):
        result["note"] = "A safety rule fired. A fixed safety message will be sent to her instead of your reply."
    return _json(result)


@tool
def flag_for_health_worker(reason: str, config: RunnableConfig) -> str:
    """Flag something for her health worker (nurse / ASHA) to follow up. Use it when
    she asks to talk to a person, reports a problem at home (money, food, family,
    transport to the hospital), or something worries you that is not a symptom.
    Symptoms are checked by the safety rules automatically; do not flag them here.

    Args:
        reason: One sentence in English saying what she said or asked, e.g. "She says she
            cries a lot and does not want to talk to anyone." Describe, never interpret:
            no condition or diagnosis names (not "depression", "infection", "anaemia").
    """
    mother_id, message_id = _ids(config)
    with Session(get_engine()) as session:
        said = session.get(Message, message_id) if message_id is not None else None
        reason = plain_reason(reason, said.body if said else None)
        _audit_tool(session, mother_id, "flag_for_health_worker", {"reason": reason})
        alert = flag_actions(session, mother_id=mother_id, reason=reason, level=AlertLevel.monitor,
                             rule_id="AGENT-FLAG", actor="agent")  # fmt: skip
        session.commit()
        return _json({"flagged": True, "alert_id": alert.id})


@tool
def ask_clarification(question: str, config: RunnableConfig) -> str:
    """Use when her message is unclear and you need ONE short question to understand
    it (e.g. which medicine she means). Then ask exactly that question in your reply.
    Do not use it for symptoms: the safety rules ask those questions themselves.

    Args:
        question: The one question you will ask her.
    """
    mother_id, _ = _ids(config)
    with Session(get_engine()) as session:
        _audit_tool(session, mother_id, "ask_clarification", {"question": question})
        session.commit()
    return _json({"ask_in_reply": question})


@tool
def add_question_for_doctor(question: str, config: RunnableConfig) -> str:
    """Note a question for her doctor. Use this for anything her verified plan
    does not answer, and for any medical question you must not answer yourself.

    Args:
        question: The question in her words (translate to English if needed).
    """
    mother_id, message_id = _ids(config)
    with Session(get_engine()) as session:
        _audit_tool(session, mother_id, "add_question_for_doctor", {"question": question})
        session.add(
            DoctorQuestion(mother_id=mother_id, question=question, asked_in_message_id=message_id)
        )
        session.commit()
        return _json({"noted": question})


@tool
def update_preferences(
    config: RunnableConfig,
    morning_reminder_time: str | None = None,
    evening_reminder_time: str | None = None,
    checkin_enabled: bool | None = None,
    checkin_time: str | None = None,
) -> str:
    """Change when she gets reminders and check-ins. Only change what she asked for.

    Args:
        morning_reminder_time: Morning medicine reminder, 24-hour "HH:MM", e.g. "08:30".
        evening_reminder_time: Evening medicine reminder, 24-hour "HH:MM", e.g. "21:00".
        checkin_enabled: Turn the optional daily check-in on (true) or off (false).
        checkin_time: Check-in time, 24-hour "HH:MM".
    """
    mother_id, _ = _ids(config)
    requested = {
        "morning_reminder_time": morning_reminder_time,
        "evening_reminder_time": evening_reminder_time,
        "checkin_enabled": checkin_enabled,
        "checkin_time": checkin_time,
    }
    changes = {k: v for k, v in requested.items() if v is not None}
    with Session(get_engine()) as session:
        _audit_tool(session, mother_id, "update_preferences", changes)
        mother = session.get(Mother, mother_id)
        if mother is None:
            session.commit()
            return _json({"error": "mother not found"})
        try:
            for key, value in changes.items():
                setattr(mother, key, value if key == "checkin_enabled" else time.fromisoformat(value))
        except ValueError:
            session.rollback()
            return _json({"error": "Times must be 24-hour HH:MM, e.g. 08:30 or 21:00."})
        mother.updated_at = utcnow()
        session.add(mother)
        session.commit()
        return _json({"updated": changes})


@tool
def generate_report(config: RunnableConfig) -> str:
    """Make her one-page PDF summary (medicines, symptoms, mood, appointments,
    questions for her doctor) and send it to her now. Use it when she asks for her
    report or summary. It is her own copy; it is not shared with anyone.
    """
    from app.agent.commands import not_ready  # local: commands imports this module's helpers
    from app.channels import get_channel
    from app.channels.base import OutgoingMessage
    from app.reports.report import CATEGORIES, write_report

    mother_id, _ = _ids(config)
    conf = config.get("configurable", {})
    with Session(get_engine()) as session:
        _audit_tool(session, mother_id, "generate_report", {})
        mother = session.get(Mother, mother_id)
        blocked = not_ready(session, mother, mother.status) if mother else "mother not found"
        if blocked:
            session.commit()
            return _json({"sent": False, "tell_her": blocked})
        try:
            path = write_report(session, mother_id, list(CATEGORIES), actor="agent", purpose="her own copy")
        except Exception as exc:
            log.warning("generate_report failed: %s", type(exc).__name__)
            session.commit()
            return _json({"sent": False, "tell_her": replies.REPORT_FAILED})
        session.commit()
    get_channel(conf.get("channel", "simulator")).send(
        OutgoingMessage(phone=conf["thread_id"], mother_id=mother_id, text=replies.REPORT_READY,
                        kind=MessageKind.reply, document=path)  # fmt: skip
    )
    return _json({"sent": True, "note": "The PDF is already sent. Just say it is sent, in one short line."})


@tool
def manage_sharing(config: RunnableConfig) -> str:
    """Use when she wants to share her report with her doctor. She will be asked
    which parts to share (the question is added to your reply automatically), and
    then gets a PDF with only those parts to forward to her doctor herself.
    Never share anything yourself.
    """
    from app.agent.commands import not_ready
    from app.reports import sharing

    mother_id, _ = _ids(config)
    with Session(get_engine()) as session:
        _audit_tool(session, mother_id, "manage_sharing", {})
        mother = session.get(Mother, mother_id)
        blocked = not_ready(session, mother, mother.status) if mother else "mother not found"
        if blocked:
            result = {"asked": False, "tell_her": blocked}
        else:
            sharing.start_share(session, mother)
            result = {"asked": True, "note": "The share question is added after your reply. Say only one short line."}
        session.commit()
        return _json(result)


TOOLS: list[BaseTool] = [
    get_care_plan,
    get_medications,
    get_appointments,
    get_timeline,
    log_observations,
    add_question_for_doctor,
    update_preferences,
    flag_for_health_worker,
    ask_clarification,
    generate_report,
    manage_sharing,
]
