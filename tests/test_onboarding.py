"""Phase 6: onboarding, check-ins and the reminder scheduler. WhatsApp sends are
faked (the `whatsapp` fixture), so no test can reach Meta."""

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlmodel import Session, col, select

from app.agent import replies
from app.agent.onboarding import parse_contact
from app.models import (
    AuditLog,
    CarePlan,
    Consent,
    Direction,
    Message,
    MessageKind,
    Mother,
    MotherStatus,
    Observation,
    PlanStatus,
    ScheduledSend,
    utcnow,
)
from app.pipelines.extract import ExtractedObservation
from app.scheduling import scheduler
from app.scheduling.policies import (
    ApptView,
    MedView,
    MotherView,
    Planned,
    apply_daily_limit,
    due_messages,
)
from data.synthetic.seed import LAKSHMI_PHONE
from tests.conftest import FakeChatModel

IST = ZoneInfo("Asia/Kolkata")


def at(hhmm: str, day: date = date(2026, 12, 12)) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), IST)


def _inbound(session: Session, phone: str, minutes_ago: int = 5, channel: str = "whatsapp") -> None:
    session.add(Message(phone=phone, direction=Direction.inbound, channel=channel, body="hi",
                        created_at=utcnow() - timedelta(minutes=minutes_ago)))  # fmt: skip
    session.commit()


def _outbound(session: Session, phone: str = LAKSHMI_PHONE) -> list[Message]:
    return list(session.exec(
        select(Message).where(Message.phone == phone, Message.direction == Direction.outbound)
        .order_by(col(Message.id))
    ).all())  # fmt: skip


def _send(client: TestClient, text: str, phone: str = LAKSHMI_PHONE) -> str:
    assert client.post("/simulator/send", data={"phone": phone, "text": text}).status_code == 202
    return _outbound_last(phone)


def _outbound_last(phone: str = LAKSHMI_PHONE) -> str:
    from app.db import get_engine

    with Session(get_engine()) as s:
        return _outbound(s, phone)[-1].body


def _reload(session: Session, mother: Mother) -> Mother:
    session.expire_all()
    fresh = session.get(Mother, mother.id)
    assert fresh is not None
    return fresh


# ---------------------------------------------------------------- onboarding


@pytest.fixture
def onboarding(lakshmi: Mother, session: Session) -> Mother:
    """Lakshmi as if her plan was just approved and the consent message sent."""
    for consent in session.exec(select(Consent)).all():
        session.delete(consent)
    lakshmi.status, lakshmi.onboarding_step, lakshmi.checkin_enabled = MotherStatus.pending, "consent", False
    session.add(lakshmi)
    session.commit()
    return lakshmi


def test_full_onboarding(client: TestClient, session: Session, onboarding: Mother, fake_llm: FakeChatModel) -> None:
    assert _send(client, "yes") == replies.ASK_REMINDER_TIMES
    assert _send(client, "3") == replies.ASK_CHECKINS
    assert _send(client, "1") == replies.ASK_CONTACT
    summary = _send(client, "Ravi 98450 12345")

    m = _reload(session, onboarding)
    assert (m.status, m.onboarding_step) == (MotherStatus.active, None)
    assert (m.morning_reminder_time, m.evening_reminder_time) == (time(9), time(21))
    assert (m.checkin_enabled, m.checkin_time, m.checkin_every_days) == (True, time(18), 1)
    (consent,) = session.exec(select(Consent)).all()
    assert consent.emergency_contacts == [{"name": "Ravi", "phone": "+919845012345", "relation": ""}]
    assert consent.wording_version == replies.CONSENT_VERSION == "v2"
    assert "Calcium 500 mg + Vitamin D3" in summary and "9 AM" in summary
    assert fake_llm.agent_inputs == [] and fake_llm.extraction_calls == 0  # all read by code


def test_a_mistyped_contact_number_is_asked_again(
    client: TestClient, session: Session, onboarding: Mother, fake_llm: FakeChatModel
) -> None:
    _send(client, "yes"), _send(client, "2"), _send(client, "1")
    assert _send(client, "Arun 000005000") == replies.CONTACT_NUMBER_UNCLEAR  # 9 digits
    assert _reload(session, onboarding).onboarding_step == "contact"
    assert fake_llm.agent_inputs == []  # the agent never pretends it was noted
    _send(client, "Arun 98450 12345")
    assert _reload(session, onboarding).status == MotherStatus.active


def test_kannada_answers_and_skip(client: TestClient, session: Session, onboarding: Mother) -> None:
    assert _send(client, "ಹೌದು") == replies.ASK_REMINDER_TIMES
    assert _send(client, "೧") == replies.ASK_CHECKINS
    assert _send(client, "ಬೇಡ") == replies.ASK_CONTACT
    _send(client, "SKIP")
    m = _reload(session, onboarding)
    assert m.status == MotherStatus.active and m.morning_reminder_time == time(7) and not m.checkin_enabled
    assert session.exec(select(Consent)).one().emergency_contacts == []


def test_no_means_no_messages(client: TestClient, session: Session, onboarding: Mother) -> None:
    assert _send(client, "NO") == replies.CONSENT_DECLINED
    m = _reload(session, onboarding)
    assert (m.status, m.onboarding_step) == (MotherStatus.stopped, None)
    assert session.exec(select(Consent)).all() == []


def test_question_mid_onboarding_is_answered_then_the_setup_question_repeated(
    client: TestClient, session: Session, onboarding: Mother, fake_llm: FakeChatModel
) -> None:
    _send(client, "yes")
    fake_llm.agent_responses = [AIMessage(content="ರಾತ್ರಿ 8.\n\n8 PM.")]
    reply = _send(client, "when is my iron tablet?")
    assert reply.startswith("ರಾತ್ರಿ 8.\n\n8 PM.") and reply.endswith(replies.ASK_REMINDER_TIMES)
    assert _reload(session, onboarding).onboarding_step == "reminders"


def test_danger_sign_mid_onboarding_still_gets_the_safety_reply(
    client: TestClient, session: Session, onboarding: Mother, fake_llm: FakeChatModel
) -> None:
    fake_llm.extraction = [ExtractedObservation(symptom="heavy bleeding", code="heavy_bleeding", subject="mother",
                                                negated=False, severity="severe", confidence=0.9, quote="bleeding a lot")]  # fmt: skip
    _send(client, "bleeding a lot")
    last = _outbound(session)[-1]
    assert last.kind == MessageKind.safety and "108" in last.body


def test_stop_mid_onboarding_ends_it(client: TestClient, session: Session, onboarding: Mother) -> None:
    _send(client, "yes")
    assert _send(client, "STOP") == replies.STOPPED
    m = _reload(session, onboarding)
    assert (m.status, m.onboarding_step) == (MotherStatus.stopped, None)
    assert _send(client, "2") != replies.ASK_CHECKINS  # no longer read as a setup answer


@pytest.mark.parametrize(("text", "expected"), [
    ("Ravi 98450 12345", {"name": "Ravi", "phone": "+919845012345", "relation": ""}),
    ("+91 98450-12345 amma", {"name": "amma", "phone": "+919845012345", "relation": ""}),
    ("9845012345", {"name": "Contact", "phone": "+919845012345", "relation": ""}),
    ("Ravi", None),
    ("Ravi 12345", None),
])  # fmt: skip
def test_parse_contact(text: str, expected: dict[str, str] | None) -> None:
    assert parse_contact(text) == expected


def _verified_plan(session: Session, mother: Mother) -> CarePlan:
    return session.exec(select(CarePlan).where(CarePlan.mother_id == mother.id,
                                               CarePlan.status == PlanStatus.verified)).one()  # fmt: skip


def test_consent_outside_whatsapp_window_waits_for_her_first_message(
    client: TestClient, session: Session, whatsapp: list[dict[str, Any]]
) -> None:
    lakshmi = session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one()
    lakshmi.status, lakshmi.channel = MotherStatus.pending, "whatsapp"
    session.add(lakshmi)
    session.commit()
    plan = _verified_plan(session, lakshmi)

    assert client.post(f"/dashboard/plans/{plan.id}/consent").status_code == 204
    assert whatsapp == [] and _reload(session, lakshmi).onboarding_step is None
    assert "Ask her to send" in client.get(f"/dashboard/plans/{plan.id}").text

    _inbound(session, LAKSHMI_PHONE)  # she sends "hi" to the Aaroh number
    client.post(f"/dashboard/plans/{plan.id}/consent")
    assert "Reply YES to agree" in whatsapp[-1]["text"]["body"]
    assert _reload(session, lakshmi).onboarding_step == "consent"
    actions = [a.action for a in session.exec(select(AuditLog).where(col(AuditLog.action).like("consent.%"))).all()]
    assert actions == ["consent.not_sent", "consent.requested"]


def test_consent_cannot_be_resent_to_an_active_mother(client: TestClient, session: Session) -> None:
    lakshmi = session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one()
    assert client.post(f"/dashboard/plans/{_verified_plan(session, lakshmi).id}/consent").status_code == 409


# ---------------------------------------------------------------- check-ins


def _pending_checkin(session: Session, mother: Mother) -> None:
    mother.checkin_pending_at = utcnow()
    session.add(mother)
    session.commit()


def test_five_good_checkins_move_to_every_two_days(client: TestClient, session: Session, lakshmi: Mother) -> None:
    for i in range(5):
        _pending_checkin(session, _reload(session, lakshmi))
        reply = _send(client, "1" if i % 2 else "good")
        assert reply == (replies.CHECKIN_GOOD_LESS_OFTEN if i == 4 else replies.CHECKIN_GOOD)
    m = _reload(session, lakshmi)
    assert (m.good_streak, m.checkin_every_days, m.checkin_pending_at) == (5, 2, None)


def test_not_good_goes_back_to_daily_and_is_logged(client: TestClient, session: Session, lakshmi: Mother) -> None:
    lakshmi.good_streak, lakshmi.checkin_every_days = 6, 2
    _pending_checkin(session, lakshmi)
    assert _send(client, "2") == replies.CHECKIN_NOT_GOOD
    m = _reload(session, lakshmi)
    assert (m.good_streak, m.checkin_every_days) == (0, 1)
    assert session.exec(select(Observation)).one().source == "checkin"


def test_checkin_answered_in_her_own_words_goes_through_safety(
    client: TestClient, session: Session, lakshmi: Mother, fake_llm: FakeChatModel
) -> None:
    _pending_checkin(session, lakshmi)
    fake_llm.extraction = [ExtractedObservation(symptom="fits", code="seizure", subject="mother", negated=False,
                                                severity="severe", confidence=0.9, quote="I had a fit")]  # fmt: skip
    _send(client, "I had a fit this morning")
    assert _outbound(session)[-1].kind == MessageKind.safety
    assert _reload(session, lakshmi).checkin_pending_at is None


def test_a_number_without_a_pending_question_is_not_a_checkin_answer(
    client: TestClient, session: Session, lakshmi: Mother, fake_llm: FakeChatModel
) -> None:
    fake_llm.agent_responses = [AIMessage(content="ಸರಿ.\n\nOK.")]
    _send(client, "1")
    assert fake_llm.agent_inputs  # went to the agent, not the check-in code
    assert _reload(session, lakshmi).good_streak == 0


# ---------------------------------------------------------------- policies (pure)

VIEW = MotherView("Asha", time(8), time(20), True, time(18), 1)
MEDS = [
    MedView("Calcium", "1 tab", ("09:00", "14:00")),
    MedView("Iron", "1 tab", ("20:00",)),
    MedView("Antibiotic", "1 tab", ("08:00", "20:00"), end=date(2026, 12, 11)),  # course over
    MedView("Paracetamol", "1 tab", ()),  # only when needed: never reminded
]
APPTS = [ApptView(7, "Stitch check", date(2026, 12, 13), time(10), "OPD 2")]


def test_morning_message_groups_the_days_doses_before_5_pm() -> None:
    (morning,) = due_messages(VIEW, MEDS, APPTS, at("08:10"), None)
    assert morning.key == "med-morning-2026-12-12" and morning.kind == MessageKind.reminder
    assert "Calcium" in morning.text and "2 PM" in morning.text
    assert "Iron" not in morning.text and "Antibiotic" not in morning.text and "Paracetamol" not in morning.text


def test_evening_message_carries_tomorrows_visit() -> None:
    (evening,) = due_messages(VIEW, MEDS, APPTS, at("20:00"), None)
    assert "Iron" in evening.text and "Stitch check" in evening.text and evening.priority == 1
    assert "10 AM" in evening.text and "OPD 2" in evening.text


def test_slots_are_due_only_within_the_grace_hour() -> None:
    assert due_messages(VIEW, MEDS, [], at("07:59"), None) == []
    assert due_messages(VIEW, MEDS, [], at("09:01"), None) == []


def test_checkins_follow_her_frequency() -> None:
    every_two = MotherView("Asha", time(8), time(20), True, time(18), 2)
    assert [p.key for p in due_messages(every_two, [], [], at("18:00"), date(2026, 12, 11))] == []
    assert [p.key for p in due_messages(every_two, [], [], at("18:00"), date(2026, 12, 10))] == ["checkin-2026-12-12"]
    off = MotherView("Asha", time(8), time(20), False, time(18), 1)
    assert due_messages(off, [], [], at("18:00"), None) == []


def test_daily_limit_keeps_the_most_important() -> None:
    items = [Planned("c", MessageKind.checkin, "", 3), Planned("m", MessageKind.reminder, "", 2),
             Planned("a", MessageKind.reminder, "", 1)]  # fmt: skip
    send, held = apply_daily_limit(items, sent_today=1, limit=3)
    assert [p.key for p in send] == ["a", "m"] and [p.key for p in held] == ["c"]
    assert apply_daily_limit(items, sent_today=3, limit=3)[0] == []


# ---------------------------------------------------------------- scheduler


def _keys(session: Session) -> dict[str, str]:
    session.expire_all()
    return {r.key: r.status for r in session.exec(select(ScheduledSend)).all()}


def test_tick_sends_each_slot_once(session: Session, lakshmi: Mother) -> None:
    assert scheduler.tick(at("08:05")) == [{"mother_id": lakshmi.id, "key": "med-morning-2026-12-12", "result": "sent"}]
    assert scheduler.tick(at("08:06")) == []  # same slot, next minute: nothing
    (reminder,) = _outbound(session)
    assert reminder.kind == MessageKind.reminder and reminder.service_initiated
    assert "Paracetamol 650 mg" in reminder.body
    assert _keys(session) == {"med-morning-2026-12-12": "sent"}


@pytest.mark.parametrize("change", [
    {"status": MotherStatus.paused}, {"status": MotherStatus.stopped}, {"status": MotherStatus.pending},
    {"onboarding_step": "checkins"},
])  # fmt: skip
def test_no_reminders_unless_active_and_set_up(session: Session, lakshmi: Mother, change: dict[str, Any]) -> None:
    for key, value in change.items():
        setattr(lakshmi, key, value)
    session.add(lakshmi)
    session.commit()
    assert scheduler.tick(at("08:05")) == [] and _outbound(session) == []


def test_no_reminders_without_a_verified_plan(session: Session, lakshmi: Mother) -> None:
    plan = _verified_plan(session, lakshmi)
    plan.status = PlanStatus.draft
    session.add(plan)
    session.commit()
    assert scheduler.tick(at("08:05")) == []


def test_daily_limit_holds_extra_messages(session: Session, lakshmi: Mother) -> None:
    for minute in range(3):  # three service messages already today (e.g. consent + 2 reminders)
        session.add(Message(mother_id=lakshmi.id, phone=LAKSHMI_PHONE, direction=Direction.outbound,
                            channel="simulator", kind=MessageKind.reminder, service_initiated=True,
                            created_at=at(f"07:0{minute}")))  # fmt: skip
    session.add(Message(mother_id=lakshmi.id, phone=LAKSHMI_PHONE, direction=Direction.outbound,
                        channel="simulator", kind=MessageKind.safety, service_initiated=True,
                        created_at=at("07:30")))  # safety never counts  # fmt: skip
    session.commit()
    assert scheduler.sent_today(session, lakshmi.id or 0, date(2026, 12, 12)) == 3
    assert scheduler.tick(at("08:05"))[0]["result"] == "held_daily_limit"
    assert scheduler.tick(at("08:10")) == []  # held once; not retried all hour


def test_checkin_is_sent_and_waits_for_her_answer(session: Session, lakshmi: Mother) -> None:
    assert [r["key"] for r in scheduler.tick(at("18:02"))] == ["checkin-2026-12-12"]
    assert _outbound(session)[-1].kind == MessageKind.checkin
    assert _reload(session, lakshmi).checkin_pending_at is not None


def test_whatsapp_reminder_outside_the_window_is_held(
    session: Session, lakshmi: Mother, whatsapp: list[dict[str, Any]]
) -> None:
    lakshmi.channel = "whatsapp"
    session.add(lakshmi)
    session.commit()
    assert scheduler.tick(at("08:05"))[0]["result"] == "held_24h_window"
    assert whatsapp == [] and _keys(session) == {"med-morning-2026-12-12": "held_24h_window"}


def test_demo_run_route(client: TestClient, session: Session) -> None:
    page = client.post("/dashboard/scheduler/run", data={"at": "08:00"})
    assert page.status_code == 200 and "med-morning-" in page.text and "sent" in page.text
    assert client.post("/dashboard/scheduler/run", data={"at": "nonsense"}).status_code == 400


def test_consent_says_who_sees_what() -> None:
    text = replies.consent_request("Lakshmi", None)
    assert "Your health worker can see what you tell me" in text
    assert "Your doctor sees only what you choose to send with SHARE" in text
