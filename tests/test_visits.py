"""Check-up visits: the report prompt the evening before, "did you go?" the morning after
(answered by code), and a missed visit on the dashboard and in her report. No test
reaches Gemini or Meta."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.agent import replies
from app.models import Alert, Appointment, AppointmentStatus, Direction, Message, Mother, utcnow
from app.reports.report import CATEGORIES, report_data, render_html
from app.scheduling import scheduler
from app.scheduling.policies import ApptView, MotherView, due_messages
from data.synthetic.seed import LAKSHMI_PHONE
from tests.conftest import FakeChatModel

IST = ZoneInfo("Asia/Kolkata")
VIEW = MotherView("Lakshmi", time(8), time(20), True, time(18), 1)
VISIT = ApptView(7, "Stitch check (day 7)", date(2026, 12, 15), time(10), "OPD 3")


def at(day: int, hour: int) -> datetime:
    return datetime(2026, 12, day, hour, 0, tzinfo=IST)


# ---------------------------------------------------------------- policy (pure)


def test_evening_before_a_visit_says_how_to_bring_her_report() -> None:
    (evening,) = due_messages(VIEW, [], [VISIT], at(14, 20), None)
    assert replies.VISIT_REPORT_HINT_EN in evening.text and replies.VISIT_REPORT_HINT_KN in evening.text
    assert "Tomorrow" in evening.text and evening.priority == 1
    (morning,) = due_messages(VIEW, [], [VISIT], at(15, 8), None)  # the day itself: no hint
    assert replies.VISIT_REPORT_HINT_EN not in morning.text


def test_morning_after_asks_once_if_she_went() -> None:
    (ask,) = due_messages(VIEW, [], [VISIT], at(16, 8), None)
    assert (ask.key, ask.pending, ask.priority) == ("visit-7", "visit:7", 1)
    assert "Did you go to your check-up (Stitch check (day 7)) on 15 December?" in ask.text
    assert due_messages(VIEW, [], [VISIT], at(16, 8), None, awaiting_answer=True) == []  # another question waits
    assert [p.key for p in due_messages(VIEW, [], [VISIT], at(18, 8), None)] == ["visit-7"]  # retried up to 3 days
    assert due_messages(VIEW, [], [VISIT], at(19, 8), None) == []


def test_no_checkin_while_the_visit_answer_waits() -> None:
    assert due_messages(VIEW, [], [], at(16, 18), None, visit_pending=True) == []
    assert [p.key for p in due_messages(VIEW, [], [], at(16, 18), None)] == ["checkin-2026-12-16"]


# ---------------------------------------------------------------- end to end


def _ask(session: Session, lakshmi: Mother) -> None:
    session.add(Message(phone=LAKSHMI_PHONE, direction=Direction.inbound, channel="simulator", body="hi",
                        created_at=utcnow() - timedelta(minutes=5)))  # fmt: skip
    session.commit()
    results = scheduler.tick(at(16, 8))
    assert {"mother_id": lakshmi.id, "key": f"visit-{_stitch(session).id}", "result": "sent"} in results
    session.expire_all()
    assert session.get(Mother, lakshmi.id).pending_action == f"visit:{_stitch(session).id}"  # type: ignore[union-attr]


def _stitch(session: Session) -> Appointment:
    return session.exec(select(Appointment).where(Appointment.scheduled_date == date(2026, 12, 15))).one()


def _send(client: TestClient, text: str) -> str:
    assert client.post("/simulator/send", data={"phone": LAKSHMI_PHONE, "text": text}).status_code == 202
    with Session(scheduler.get_engine()) as s:
        return s.exec(select(Message).where(Message.direction == Direction.outbound)
                      .order_by(col(Message.id).desc())).first().body  # type: ignore[union-attr]  # fmt: skip


def test_she_went(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    lakshmi = session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one()
    _ask(session, lakshmi)
    calls = fake_llm.extraction_calls
    assert _send(client, "1") == replies.VISIT_DONE
    assert fake_llm.extraction_calls == calls  # read by code, not the model
    session.expire_all()
    assert _stitch(session).status == AppointmentStatus.done
    assert session.exec(select(Alert)).first() is None
    html = render_html(report_data(session, lakshmi.id or 0, list(CATEGORIES)))
    assert "attended" in html and "missed check-up" not in html


def test_she_missed_it(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    lakshmi = session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one()
    _ask(session, lakshmi)
    assert _send(client, "2") == replies.VISIT_MISSED
    session.expire_all()
    assert _stitch(session).status == AppointmentStatus.missed
    (alert,) = session.exec(select(Alert)).all()
    assert alert.rule_id == "VISIT-MISSED" and "Missed check-up: Stitch check (day 7) on 15 Dec" in alert.reason
    assert "Missed check-up" in client.get("/dashboard").text
    html = render_html(report_data(session, lakshmi.id or 0, list(CATEGORIES)))
    assert 'class="missed"' in html and "missed check-up: Stitch check (day 7)" in html  # highlighted in her PDF
    assert session.get(Mother, lakshmi.id).pending_action is None  # type: ignore[union-attr]


def test_other_words_let_the_question_lapse(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    from langchain_core.messages import AIMessage

    lakshmi = session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one()
    _ask(session, lakshmi)
    fake_llm.agent_responses = [AIMessage(content="ರಾತ್ರಿ 8 ಕ್ಕೆ.\n\nAt 8 PM.")]
    assert _send(client, "which tablet at night?").startswith("ರಾತ್ರಿ 8 ಕ್ಕೆ.")
    session.expire_all()
    assert _stitch(session).status == AppointmentStatus.scheduled
    assert session.get(Mother, lakshmi.id).pending_action is None  # type: ignore[union-attr]


# ---------------------------------------------------------------- overdue alerts (dashboard)


def test_unopened_serious_alerts_are_overdue_and_go_first(client: TestClient, session: Session) -> None:
    from app.models import AlertLevel, AlertStatus
    from app.web.dashboard import is_overdue, needs_attention, waited

    lakshmi = session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one()
    now = utcnow()
    old_urgent = Alert(mother_id=lakshmi.id or 0, level=AlertLevel.urgent, rule_id="M-FEVER", reason="Fever",
                       created_at=now - timedelta(minutes=45))  # fmt: skip
    new_emergency = Alert(mother_id=lakshmi.id or 0, level=AlertLevel.emergency, rule_id="M-BLEED-HEAVY",
                          reason="Heavy bleeding", created_at=now - timedelta(minutes=2))  # fmt: skip
    old_monitor = Alert(mother_id=lakshmi.id or 0, level=AlertLevel.monitor, rule_id="M-ROUTINE", reason="Tired",
                        created_at=now - timedelta(hours=5))  # fmt: skip
    seen = Alert(mother_id=lakshmi.id or 0, level=AlertLevel.urgent, rule_id="M-WOUND", reason="Wound",
                 created_at=now - timedelta(hours=2), status=AlertStatus.acknowledged)  # fmt: skip
    session.add_all([old_urgent, new_emergency, old_monitor, seen])
    session.commit()

    assert [is_overdue(a, now) for a in (old_urgent, new_emergency, old_monitor, seen)] == [True, False, False, False]
    assert [a.reason for a in needs_attention(session)][:2] == ["Fever", "Heavy bleeding"]  # overdue first
    assert (waited(47), waited(125), waited(120), waited(3000)) == ("47 min", "2 h 5 min", "2 h", "2 days")

    page = client.get("/dashboard").text
    assert "waiting 45 min" in page and "1 waiting too long" in page and "overdue" in page


def test_evaluation_page_shows_the_last_run(client: TestClient) -> None:
    page = client.get("/dashboard/evaluation")
    assert page.status_code == 200
    text = page.text
    assert "paper fields read right" in text and "danger signs missed" in text and "false alarms" in text
    assert "<table class='eval'>" in text and "Limits" in text and "pending clinician review" in text
    assert "<script" not in text.split("<main", 1)[1].split("</main>", 1)[0]  # results.md is escaped, not run


def test_she_is_greeted_by_name_and_the_question_comes_last(session: Session, lakshmi: Mother) -> None:
    from app.agent.context import spoken_name

    assert (spoken_name("Shwetha (synthetic)"), spoken_name("Lakshmi"), spoken_name("(x)")) == ("Shwetha", "Lakshmi", "(x)")
    lakshmi.name = "Lakshmi (synthetic)"
    session.add(lakshmi)
    session.add(Message(phone=LAKSHMI_PHONE, direction=Direction.inbound, channel="simulator", body="hi",
                        created_at=utcnow() - timedelta(minutes=5)))  # fmt: skip
    session.commit()
    results = scheduler.tick(at(16, 8))
    assert [r["key"] for r in results][-1].startswith("visit-")  # under the morning reminder, not above it
    session.expire_all()
    last = session.exec(select(Message).where(Message.direction == Direction.outbound).order_by(col(Message.id).desc())).first()
    assert last is not None and last.body.startswith("ನಮಸ್ಕಾರ Lakshmi.") and "(synthetic)" not in last.body
