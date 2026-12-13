"""Onboarding after a health worker approves her plan, and answers to check-ins.

    consent (YES/NO) -> reminders (1/2/3) -> checkins (1/2/3) -> contact (name + number / SKIP)
    -> plan summary; status becomes active and reminders start.

`handle_answer` only takes messages that ARE an expected answer ("yes", "2",
"Ravi 98450 12345"). Anything else returns None and goes on through extraction,
safety and the agent, so a danger sign typed mid-onboarding is never swallowed.
Code, not the model, reads these answers.
"""

import logging
import re
from datetime import time

from sqlmodel import Session, col, select

from app.agent import replies
from app.agent.context import spoken_name, today_local
from app.audit import audit
from app.channels import get_channel
from app.channels.base import OutgoingMessage, OutsideWindowError
from app.db import get_engine
from app.models import (
    Appointment,
    CarePlan,
    Consent,
    Medication,
    MessageKind,
    Mother,
    MotherStatus,
    Observation,
    PlanStatus,
    Subject,
    utcnow,
)
from app.scheduling.policies import GOOD_STREAK_FOR_LESS_OFTEN, ApptView, MedView, plan_summary

log = logging.getLogger(__name__)

STEPS = ("consent", "reminders", "checkins", "contact")
_STRIP = " \t\r\n.!?,;:\"'"
_KN_DIGITS = str.maketrans("೦೧೨೩೪೫೬೭೮೯", "0123456789")

YES = {"yes", "y", "yes please", "ok", "okay", "haudu", "houdu", "howdu", "hu", "sari", "agree", "i agree",
       "ಹೌದು", "ಸರಿ", "ಒಪ್ಪಿಗೆ", "ಒಪ್ಪುತ್ತೇನೆ"}  # fmt: skip
NO = {"no", "n", "illa", "beda", "bekilla", "no thanks", "ಇಲ್ಲ", "ಬೇಡ"}
SKIP = {"skip", "no", "illa", "beda", "none", "nobody", "ಬೇಡ", "ಇಲ್ಲ", "ಯಾರೂ ಬೇಡ"}
GOOD = {"1", "good", "fine", "ok", "okay", "chennagide", "chennagiddini", "chennagiddeeni", "ಚೆನ್ನಾಗಿದ್ದೇನೆ", "ಚೆನ್ನಾಗಿದೆ"}
NOT_GOOD = {"2", "not good", "not so good", "bad", "chennagilla", "ಚೆನ್ನಾಗಿಲ್ಲ", "ಅಷ್ಟು ಚೆನ್ನಾಗಿಲ್ಲ"}

REMINDER_CHOICES = {"1": (time(7), time(19)), "2": (time(8), time(20)), "3": (time(9), time(21))}
CHECKIN_CHOICES = {"1": time(18), "2": time(10), "3": None}


def _norm(text: str | None) -> str:
    return (text or "").strip(_STRIP).lower().translate(_KN_DIGITS)


def question_for(step: str | None) -> str | None:
    """The question she still has to answer (for re-asking, and for the agent prompt)."""
    return {"consent": replies.ASK_CONSENT_AGAIN, "reminders": replies.ASK_REMINDER_TIMES, "checkins": replies.ASK_CHECKINS,
            "contact": replies.ASK_CONTACT}.get(step or "")  # fmt: skip


def pending_question(session: Session, mother: Mother) -> str | None:
    """What we are still waiting for her to answer (setup step, or a SHARE choice)."""
    if mother.onboarding_step:
        return question_for(mother.onboarding_step)
    if mother.pending_action == "share":
        return replies.SHARE_CHOOSE
    return None


def start_onboarding(session: Session, mother: Mother) -> None:
    """Called when the consent message is sent. Caller commits."""
    mother.onboarding_step = "consent"
    mother.status = MotherStatus.pending
    mother.updated_at = utcnow()
    session.add(mother)


def send_consent(plan_id: int) -> str:
    """Send the consent message for a verified plan on her channel and start onboarding.
    Returns "sent", "outside_window" (WhatsApp: she must message first) or "failed"."""
    with Session(get_engine()) as session:
        plan = session.get(CarePlan, plan_id)
        assert plan is not None and plan.status == PlanStatus.verified  # never before verification
        mother = session.get(Mother, plan.mother_id)
        assert mother is not None and mother.id is not None
        text = replies.consent_request(spoken_name(mother.name), plan.delivery.get("hospital"))
        phone, mother_id, channel = mother.phone, mother.id, mother.channel

    try:
        get_channel(channel).send(
            OutgoingMessage(phone=phone, mother_id=mother_id, text=text,
                            kind=MessageKind.consent, service_initiated=True)  # fmt: skip
        )
        result = "sent"
    except OutsideWindowError:
        result = "outside_window"
    except Exception:
        log.exception("consent message not sent")
        result = "failed"

    with Session(get_engine()) as session:
        mother = session.get(Mother, mother_id)
        assert mother is not None
        if result == "sent":
            start_onboarding(session, mother)
        audit(session, actor="system", action=f"consent.{'requested' if result == 'sent' else 'not_sent'}",
              mother_id=mother_id, detail={"plan_id": plan_id, "wording_version": replies.CONSENT_VERSION,
                                           "channel": channel, "result": result})  # fmt: skip
        session.commit()
    return result


def consent_status(session: Session, mother_id: int) -> dict[str, str] | None:
    """Latest consent send attempt, for the dashboard: {"result", "channel"}."""
    from app.models import AuditLog

    entry = session.exec(
        select(AuditLog).where(AuditLog.mother_id == mother_id,
                               col(AuditLog.action).in_(["consent.requested", "consent.not_sent"]))
        .order_by(col(AuditLog.id).desc())
    ).first()  # fmt: skip
    if entry is None:
        return None
    return {"result": str(entry.detail.get("result", "sent")), "channel": str(entry.detail.get("channel", ""))}


def parse_contact(text: str) -> dict[str, str] | None:
    """'Ravi 98450 12345' -> {name, phone}. None if there is no phone number."""
    from app.web.dashboard import normalise_phone  # same rules as the dashboard form

    match = re.search(r"\+?[\d][\d\s-]{8,16}\d", text)
    if not match:
        return None
    phone = normalise_phone(match.group(0))
    if phone is None:
        return None
    name = (text[: match.start()] + " " + text[match.end():]).strip(_STRIP + " -")
    return {"name": name or "Contact", "phone": phone, "relation": ""}


def _current_consent(session: Session, mother_id: int) -> Consent | None:
    return session.exec(
        select(Consent)
        .where(Consent.mother_id == mother_id, col(Consent.revoked_at).is_(None))
        .order_by(col(Consent.given_at).desc())
    ).first()


def summary_for(session: Session, mother: Mother) -> str:
    plan = session.exec(
        select(CarePlan).where(CarePlan.mother_id == mother.id, CarePlan.status == PlanStatus.verified)
        .order_by(col(CarePlan.verified_at).desc())
    ).first()  # fmt: skip
    meds = session.exec(select(Medication).where(Medication.care_plan_id == plan.id)).all() if plan else []
    appts = session.exec(select(Appointment).where(Appointment.mother_id == mother.id)).all()
    return plan_summary(
        spoken_name(mother.name),
        [MedView(m.name, m.dose, tuple(m.times), m.instructions, m.start_date, m.end_date) for m in meds if m.active],
        [ApptView(a.id or 0, a.title, a.scheduled_date, a.scheduled_time, a.location) for a in appts],
        today_local(), mother.morning_reminder_time, mother.evening_reminder_time,
    )  # fmt: skip


def handle_answer(session: Session, mother: Mother, text: str | None) -> replies.Reply | None:
    """If `text` answers the onboarding step, her SHARE choice, the call offer, the
    "did you go to your check-up?" question or a pending check-in, apply it and return
    the reply. Otherwise None. Caller commits."""
    if mother.onboarding_step:
        reply = _onboarding(session, mother, text)
    elif mother.pending_action == "share":
        from app.reports.sharing import handle_share_answer  # local: avoids an import cycle

        return handle_share_answer(session, mother, text)
    elif mother.pending_action == "call_offer":
        from app.support.mood import handle_call_answer

        answer = handle_call_answer(session, mother, text)
        if answer is not None or mother.checkin_pending_at is None:
            return answer
        reply = _checkin(session, mother, text)  # not a call request: maybe a check-in answer
    elif (mother.pending_action or "").startswith("visit:"):
        from app.scheduling.visits import handle_visit_answer

        answer = handle_visit_answer(session, mother, text)
        if answer is not None or mother.checkin_pending_at is None:
            return answer
        reply = _checkin(session, mother, text)
    elif mother.checkin_pending_at is not None:
        reply = _checkin(session, mother, text)
    else:
        return None
    return replies.Reply(reply) if reply is not None else None


def _onboarding(session: Session, mother: Mother, text: str | None) -> str | None:
    answer = _norm(text)
    step = mother.onboarding_step
    assert mother.id is not None
    reply: str | None = None

    if step == "consent":
        if answer in YES:
            session.add(Consent(mother_id=mother.id, wording_version=replies.CONSENT_VERSION))
            mother.onboarding_step, reply = "reminders", replies.ASK_REMINDER_TIMES
        elif answer in NO:
            mother.onboarding_step, mother.status, reply = None, MotherStatus.stopped, replies.CONSENT_DECLINED
    elif step == "reminders":
        choice = answer if answer in REMINDER_CHOICES else ("2" if answer in YES else answer)
        if choice in REMINDER_CHOICES:
            mother.morning_reminder_time, mother.evening_reminder_time = REMINDER_CHOICES[choice]
            mother.onboarding_step, reply = "checkins", replies.ASK_CHECKINS
    elif step == "checkins":
        choice = answer if answer in CHECKIN_CHOICES else ("3" if answer in NO else answer)
        if choice in CHECKIN_CHOICES:
            at = CHECKIN_CHOICES[choice]
            mother.checkin_enabled, mother.checkin_time = at is not None, at or mother.checkin_time
            mother.checkin_every_days, mother.good_streak = 1, 0
            mother.onboarding_step, reply = "contact", replies.ASK_CONTACT
    elif step == "contact":
        contact = None if answer in SKIP else parse_contact(text or "")
        if answer in SKIP or contact:
            consent = _current_consent(session, mother.id)
            if consent is not None:
                consent.emergency_contacts = [contact] if contact else []
                session.add(consent)
            mother.onboarding_step, mother.status = None, MotherStatus.active
            reply = summary_for(session, mother)
        elif len(re.findall(r"\d", text or "")) >= 6:  # she tried to send a number, but it is not one
            reply = replies.CONTACT_NUMBER_UNCLEAR

    if reply is None:
        return None
    mother.updated_at = utcnow()
    session.add(mother)
    audit(session, actor="mother", action=f"onboarding.{step}", mother_id=mother.id,
          detail={"next": mother.onboarding_step, "status": MotherStatus(mother.status).value})  # fmt: skip
    return reply


def _checkin(session: Session, mother: Mother, text: str | None) -> str | None:
    answer = _norm(text)
    assert mother.id is not None
    if answer in GOOD:
        mother.good_streak += 1
        if mother.good_streak >= GOOD_STREAK_FOR_LESS_OFTEN and mother.checkin_every_days == 1:
            mother.checkin_every_days, reply = 2, replies.CHECKIN_GOOD_LESS_OFTEN
        else:
            reply = replies.CHECKIN_GOOD
        result = "good"
    elif answer in NOT_GOOD:
        mother.good_streak, mother.checkin_every_days, reply, result = 0, 1, replies.CHECKIN_NOT_GOOD, "not_good"
        session.add(Observation(mother_id=mother.id, symptom="not feeling good (check-in)", code="other",
                                subject=Subject.mother, quote=text, source="checkin"))  # fmt: skip
    else:
        # Her own words: clear the pending check-in and let extraction, safety and the agent read them.
        mother.checkin_pending_at = None
        session.add(mother)
        return None
    mother.checkin_pending_at = None
    session.add(mother)
    audit(session, actor="mother", action="checkin.answer", mother_id=mother.id,
          detail={"answer": result, "good_streak": mother.good_streak, "every_days": mother.checkin_every_days})  # fmt: skip
    return reply
