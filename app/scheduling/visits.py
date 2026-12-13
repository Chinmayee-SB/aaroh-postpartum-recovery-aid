"""Her answer to "Did you go to your check-up?" (sent the morning after a visit, see
policies.due_messages). Read by code, never by the model:

    1 / yes -> the visit is marked done ("attended" in her report)
    2 / no  -> the visit is marked missed, highlighted in her report, and her health
               worker gets an alert to help her get a new date
    anything else -> the question lapses quietly and her message is handled as usual
"""

from sqlmodel import Session

from app.agent import replies
from app.audit import audit
from app.models import AlertLevel, Appointment, AppointmentStatus, Mother

MISSED_RULE = "VISIT-MISSED"

WENT = {"1", "went", "i went", "yes i went", "hogidde", "hogiddini", "hodhe", "ಹೋಗಿದ್ದೆ", "ಹೋಗಿದ್ದೇನೆ"}
NOT_WENT = {"2", "could not go", "couldn't go", "did not go", "didn't go", "not went", "hogilla", "hogalilla",
            "hogoke aaglilla", "ಹೋಗಲಿಲ್ಲ", "ಹೋಗಲು ಆಗಲಿಲ್ಲ"}  # fmt: skip


def pending_visit_id(mother: Mother) -> int | None:
    action = mother.pending_action or ""
    return int(action.split(":", 1)[1]) if action.startswith("visit:") and action[6:].isdigit() else None


def handle_visit_answer(session: Session, mother: Mother, text: str | None) -> replies.Reply | None:
    """Caller commits."""
    from app.agent.onboarding import NO, YES, _norm  # local: onboarding imports the scheduler's policies
    from app.safety.actions import flag_for_health_worker  # local: actions imports the agent layer

    assert mother.id is not None
    appt_id = pending_visit_id(mother)
    mother.pending_action = None
    session.add(mother)
    answer = _norm(text)
    went = answer in WENT or answer in YES
    missed = answer in NOT_WENT or answer in NO
    appt = session.get(Appointment, appt_id) if appt_id is not None else None
    if appt is None or appt.mother_id != mother.id or not (went or missed):
        return None

    appt.status = AppointmentStatus.done if went else AppointmentStatus.missed
    session.add(appt)
    audit(session, actor="mother", action="visit.answer", mother_id=mother.id,
          detail={"appointment_id": appt.id, "status": appt.status.value})  # fmt: skip
    if went:
        return replies.Reply(replies.VISIT_DONE)
    day = appt.scheduled_date.strftime("%d %b").lstrip("0")
    flag_for_health_worker(session, mother_id=mother.id, level=AlertLevel.monitor, rule_id=MISSED_RULE,
                           reason=f"Missed check-up: {appt.title} on {day}. She could not go; please help her get a new date.")  # fmt: skip
    return replies.Reply(replies.VISIT_MISSED)
