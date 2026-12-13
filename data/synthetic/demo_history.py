"""A week of synthetic history for the demo: two more mothers, Pooja and Ramya, so the
dashboard shows what only time can show (resolved alerts with outcomes, a call request,
a missed check-up, an overdue alert, copies of reports, check-in answers, a question for
the doctor) while the live parts (registering a mother, her chat) are recorded live.

    python -m data.synthetic.seed --reset --demo   # stop the server first

SYNTHETIC DATA ONLY. Their plans match their synthetic papers (eval cases 04 and 05,
`data/synthetic/discharge/cases/`). Everything runs through the app's own code: the
conversation graph, the fixed safety rules, the scheduler, the dashboard actions and
the report writer. Only Gemini is replaced, by the scripted answers below (no quota is
spent), and each step's records are then dated to when it "happened".
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import Field
from sqlalchemy import func, text
from sqlmodel import Session, SQLModel, col, select

from app.agent import onboarding
from app.config import get_settings
from app.db import get_engine
from app.models import (
    Alert,
    Appointment,
    CarePlan,
    DeliveryType,
    Medication,
    Mother,
    MotherStatus,
    PlanStatus,
)
from app.pipelines.extract import ExtractedObservation, ExtractionResult
from app.scheduling import scheduler
from app.scheduling.policies import apply_daily_limit, due_messages

IST = ZoneInfo("Asia/Kolkata")
HEALTH_WORKER = "S. Kavya, ASHA (synthetic)"
WARNING_SIGNS = [
    "Heavy bleeding (soaking a pad in less than an hour) or large clots",
    "Fever or chills",
    "Severe headache, blurred vision or fits",
    "Difficulty breathing or chest pain",
    "Severe pain in the abdomen",
    "Foul-smelling vaginal discharge",
    "Stitches red, swollen, oozing pus or opening",
    "Pain, redness or swelling in one leg",
]


# ---------------------------------------------------------------- scripted "Gemini"


class Scripted(BaseChatModel):
    """Plays back the agent replies and symptom extractions written in this file."""

    replies: list[AIMessage] = Field(default_factory=list)
    found: list[ExtractedObservation] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted-demo"

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        if not self.replies:
            raise RuntimeError("demo history: no scripted reply left")
        return ChatResult(generations=[ChatGeneration(message=self.replies.pop(0))])

    def bind_tools(self, tools: Any, **kwargs: Any) -> "Scripted":  # type: ignore[override]
        return self

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable:  # type: ignore[override]
        return RunnableLambda(lambda _: ExtractionResult(observations=list(self.found)))


def found(code: str, symptom: str, quote: str, severity: str = "unknown") -> ExtractedObservation:
    return ExtractedObservation(symptom=symptom, code=code, subject="mother", negated=False,  # type: ignore[arg-type]
                                severity=severity, confidence=0.9, quote=quote)  # type: ignore[arg-type]  # fmt: skip


def reply(kn: str, en: str) -> AIMessage:
    return AIMessage(content=f"{kn}\n\n{en}")


# ---------------------------------------------------------------- dating each step


def _stamped() -> list[Any]:
    return [t for t in SQLModel.metadata.sorted_tables if "created_at" in t.c and "id" in t.c]


@contextmanager
def happened(at: datetime) -> Iterator[None]:
    """Rows created inside the block are dated `at`, one second apart, in order."""
    engine = get_engine()
    with engine.connect() as conn:
        before = {t.name: conn.execute(select(func.max(t.c.id))).scalar() or 0 for t in _stamped()}
    yield
    base = at.astimezone(ZoneInfo("UTC")).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")
    with engine.begin() as conn:
        for t in _stamped():
            conn.execute(text(f"UPDATE {t.name} SET created_at = datetime(:base, '+' || (id - :since) || ' seconds') "
                              f"WHERE id > :since"), {"base": base, "since": before[t.name]})  # fmt: skip


def ist(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), IST)


# ---------------------------------------------------------------- the two mothers


def _mother(session: Session, *, name: str, phone: str, age: int, delivered: date, discharged: date,
            kind: DeliveryType, kind_text: str, hospital: str, baby_g: int, risks: list[str],
            meds: list[tuple[str, str, list[str], date | None, str | None]],
            visits: list[tuple[str, str, date, str]]) -> int:  # fmt: skip
    """Registered from her papers and verified by a nurse, waiting for her consent."""
    mother = Mother(phone=phone, name=name, language="kn", age=age, delivery_date=delivered, delivery_type=kind,
                    delivery_hospital=hospital, baby_birth_weight_g=baby_g, status=MotherStatus.pending,
                    created_at=ist(discharged, "10:30"))  # fmt: skip
    session.add(mother)
    session.flush()
    assert mother.id is not None
    plan = CarePlan(mother_id=mother.id, status=PlanStatus.verified, risk_factors=risks, warning_signs=WARNING_SIGNS,
                    delivery={"date": delivered.isoformat(), "type": kind_text, "discharge_date": discharged.isoformat(),
                              "hospital": hospital, "baby": f"Live baby, {baby_g / 1000:.2f} kg"},
                    instructions=["Breastfeed the baby on demand.", "Eat iron-rich food and drink plenty of water."],
                    verified_by="S. Kavya, staff nurse (synthetic)", verified_at=ist(discharged, "11:00"),
                    created_at=ist(discharged, "10:30"))  # fmt: skip
    session.add(plan)
    session.flush()
    for med, dose, times, end, how in meds:
        session.add(Medication(mother_id=mother.id, care_plan_id=plan.id, name=med, dose=dose, times=times,
                               instructions=how, start_date=discharged, end_date=end))  # fmt: skip
    for title, kind_, day, at in visits:
        session.add(Appointment(mother_id=mother.id, care_plan_id=plan.id, title=title, kind=kind_, scheduled_date=day,
                                scheduled_time=time.fromisoformat(at), location=hospital))  # fmt: skip
    session.commit()
    return plan.id or 0


def _remind(mother_id: int, at: datetime) -> None:
    """What the scheduler sends her at `at` (her own reminders, check-in, small steps)."""
    with Session(get_engine()) as session:
        mother = session.get(Mother, mother_id)
        assert mother is not None
        views = scheduler._views(session, mother)
        if views is None:
            return
        view, meds, appts = views
        planned = due_messages(view, meds, appts, at, scheduler._last_checkin_day(session, mother_id),
                               awaiting_answer=mother.pending_action is not None or mother.checkin_pending_at is not None,
                               visit_pending=(mother.pending_action or "").startswith("visit:"))  # fmt: skip
        done = set(session.exec(select(scheduler.ScheduledSend.key).where(scheduler.ScheduledSend.mother_id == mother_id)).all())
        planned = [p for p in planned if p.key not in done]
        sent = scheduler.sent_today(session, mother_id, at.date())
        session.expunge(mother)
    to_send, _ = apply_daily_limit(planned, sent, get_settings().max_daily_messages)
    for item in sorted(to_send, key=lambda p: p.pending is not None):
        scheduler._send(mother, item)


def build(client: TestClient, fake: Scripted, today: date, now: datetime) -> None:
    """Pooja and Ramya, with about a week of history ending a little before `now`."""

    def say(phone: str, words: str, at: datetime, *, symptoms: list[ExtractedObservation] | None = None,
            answer: AIMessage | list[AIMessage] | None = None) -> None:  # fmt: skip
        fake.found = symptoms or []
        fake.replies = answer if isinstance(answer, list) else ([answer] if answer else [])
        with happened(at):
            assert client.post("/simulator/send", data={"phone": phone, "text": words}).status_code == 202
        assert not fake.replies, f"demo history: unused scripted reply after {words!r}"

    def remind(mother_id: int, at: datetime) -> None:
        with happened(at):
            _remind(mother_id, at)

    def health_worker(alert_id: int, at: datetime, *, message: str | None = None, resolve: str | None = None) -> None:
        with happened(at):
            if message:
                client.post(f"/dashboard/alerts/{alert_id}/message",
                            data={"text": message, "sender": HEALTH_WORKER, "next_page": "/dashboard"})  # fmt: skip
            if resolve:
                client.post(f"/dashboard/alerts/{alert_id}/resolve", data={"resolution": resolve, "next_page": "/dashboard"})
        stamp = at.astimezone(ZoneInfo("UTC"))
        with Session(get_engine()) as s:
            alert = s.get(Alert, alert_id)
            assert alert is not None
            if message:
                alert.contacted_at = stamp
            if resolve:
                alert.resolved_at = stamp + timedelta(minutes=2)
            s.add(alert)
            s.commit()

    def alert_id(mother_id: int, rule: str) -> int:
        with Session(get_engine()) as s:
            row = s.exec(select(Alert).where(Alert.mother_id == mother_id, Alert.rule_id == rule)
                         .order_by(col(Alert.id).desc())).first()  # fmt: skip
            assert row is not None and row.id is not None, rule
            return row.id

    def day(n: int) -> date:
        return today - timedelta(days=n)

    # -- the papers, verified by the nurse (eval cases 04 and 05)
    with Session(get_engine()) as session:
        pooja_plan = _mother(
            session, name="Pooja (synthetic)", phone="+910000000013", age=23, delivered=date(2026, 12, 4),
            discharged=date(2026, 12, 6), kind=DeliveryType.vaginal, kind_text="Normal vaginal delivery with episiotomy",
            hospital="Synthetic General Hospital, Hassan", baby_g=2800, risks=["Type 2 diabetes mellitus"],
            meds=[("Metformin 500 mg", "1 tablet", ["08:00", "20:00"], date(2027, 1, 17), "after food"),
                  ("Ferrous sulphate + Folic acid", "1 tablet", ["08:00"], date(2027, 3, 6), "after food"),
                  ("Calcium 500 mg + Vitamin D3", "1 tablet", ["08:00", "20:00"], date(2027, 3, 6), None),
                  ("Paracetamol 500 mg", "1 tablet", [], None, "only when needed, for pain")],
            visits=[("Episiotomy wound check", "stitch_check", date(2026, 12, 14), "10:00"),
                    ("6-week postnatal check-up", "postnatal_6_week", date(2027, 1, 15), "10:00")],
        )  # fmt: skip
        ramya_plan = _mother(
            session, name="Ramya (synthetic)", phone="+910000000015", age=30, delivered=date(2026, 11, 30),
            discharged=date(2026, 12, 4), kind=DeliveryType.c_section, kind_text="Elective LSCS for breech presentation",
            hospital="Synthetic Taluk Hospital, Kunigal", baby_g=2850, risks=[],
            meds=[("Metronidazole 400 mg", "1 tablet", ["08:00", "14:00", "20:00"], date(2026, 12, 8), "after food"),
                  ("Ferrous sulphate + Folic acid", "1 tablet", ["08:00"], date(2027, 3, 13), "after food"),
                  ("Calcium 500 mg + Vitamin D3", "1 tablet", ["08:00", "14:00"], date(2027, 1, 14), None),
                  ("Vitamin B-complex", "1 capsule", ["14:00"], date(2027, 1, 2), None),
                  ("Paracetamol 650 mg", "1 tablet", [], None, "only when needed, for pain")],
            visits=[("Suture removal", "suture_removal", date(2026, 12, 11), "11:30"),
                    ("6-week postnatal check-up", "postnatal_6_week", date(2027, 1, 11), "10:00")],
        )  # fmt: skip
        pooja = session.exec(select(Mother).where(Mother.phone == "+910000000013")).one().id or 0
        ramya = session.exec(select(Mother).where(Mother.phone == "+910000000015")).one().id or 0
    P, R = "+910000000013", "+910000000015"

    # -- consent and setup (the day after each went home)
    with happened(ist(date(2026, 12, 5), "10:00")):
        onboarding.send_consent(ramya_plan)
    for i, words in enumerate(["YES", "2", "1", "Suresh 00000 00016"]):
        say(R, words, ist(date(2026, 12, 5), f"10:{20 + i * 2}"))
    with happened(ist(date(2026, 12, 7), "11:00")):
        onboarding.send_consent(pooja_plan)
    for i, words in enumerate(["YES", "2", "1", "Mohan 00000 00014"]):
        say(P, words, ist(date(2026, 12, 7), f"11:{15 + i * 2}"))

    # -- the days since: reminders, check-ins and what each of them said
    start = min(date(2026, 12, 8), day(5))
    d = start
    while d < today:
        for mother_id in (ramya, pooja):
            remind(mother_id, ist(d, "08:00"))
            remind(mother_id, ist(d, "11:00"))  # small steps, when she has some
        if d == date(2026, 12, 12):  # the morning after Ramya's suture removal
            say(R, "2", ist(d, "09:10"))  # "No, I could not go"
            health_worker(alert_id(ramya, "VISIT-MISSED"), ist(d, "12:40"),
                          message="Namaskara Ramya. I have asked OPD to remove your stitches on Monday at 11:30. "
                                  "I will call you on Sunday evening to remind you.")  # fmt: skip
        if d == day(3):  # Pooja: a hard day
            remind(pooja, ist(d, "18:00"))
            say(P, "2", ist(d, "18:20"))  # "Not so good"
            say(P, "ರಾತ್ರಿ ನಿದ್ದೆ ಬರ್ತಿಲ್ಲ, ತುಂಬಾ ಸುಸ್ತು", ist(d, "18:24"),
                symptoms=[found("poor_sleep", "poor sleep", "ರಾತ್ರಿ ನಿದ್ದೆ ಬರ್ತಿಲ್ಲ"), found("tiredness", "tiredness", "ತುಂಬಾ ಸುಸ್ತು")],
                answer=reply("ರಾತ್ರಿ ನಿದ್ದೆ ಇಲ್ಲದೆ ಸುಸ್ತಾಗುವುದು ತುಂಬಾ ಕಷ್ಟ, Pooja. ಎಷ್ಟು ದಿನದಿಂದ ಹೀಗಿದೆ?",
                             "Not sleeping at night and feeling this tired is really hard, Pooja. How many days has it been like this?"))  # fmt: skip
            say(P, "ಬೇಡ, ಪರವಾಗಿಲ್ಲ. ಮೂರು ದಿನ ಆಯ್ತು", ist(d, "18:31"),
                answer=reply("ಸರಿ, Pooja. ಹೆಚ್ಚಾದರೆ ಅಥವಾ ಏನಾದರೂ ಬೇಕಾದರೆ ಯಾವಾಗ ಬೇಕಾದರೂ ಬರೆಯಿರಿ.",
                             "Okay, Pooja. If it gets worse or you need anything, write to me any time."))  # fmt: skip
        if d == day(2):  # Pooja feels alone; asks for a call
            remind(pooja, ist(d, "18:00"))
            say(P, "ಯಾರೂ ನನ್ನ ಜೊತೆ ಮಾತಾಡಲ್ಲ, ಒಬ್ಬಳೇ ಇದ್ದೀನಿ ಅನ್ನಿಸುತ್ತೆ", ist(d, "18:12"),
                symptoms=[found("low_mood", "feeling alone", "ಯಾರೂ ನನ್ನ ಜೊತೆ ಮಾತಾಡಲ್ಲ, ಒಬ್ಬಳೇ ಇದ್ದೀನಿ ಅನ್ನಿಸುತ್ತೆ")],
                answer=reply("ಒಬ್ಬಂಟಿ ಅನ್ನಿಸುವುದು ತುಂಬಾ ನೋವು ಕೊಡುತ್ತದೆ, Pooja. ನನಗೆ ಹೇಳಿದ್ದು ಒಳ್ಳೆಯದಾಯಿತು.",
                             "Feeling this alone really hurts, Pooja. I am glad you told me."))  # fmt: skip
            with Session(get_engine()) as s:  # her small steps start from the day she said it
                m = s.get(Mother, pooja)
                assert m is not None
                m.support_from = d
                s.add(m)
                s.commit()
            say(P, "1", ist(d, "18:15"))  # yes, call me
            call = alert_id(pooja, "CALL-REQUEST")
            health_worker(call, ist(d, "18:50"),
                          message="Namaskara Pooja, this is Kavya. I will call you in 10 minutes.",
                          resolve="Spoke to her: she is okay")  # fmt: skip
            health_worker(alert_id(pooja, "M-MOOD"), ist(d + timedelta(days=1), "16:30"), resolve="Visited her at home")
        if d == day(1):  # Pooja asks something only her doctor can answer, and a plan question
            say(P, "ಹಾಲು ಕುಡಿಸುವಾಗ metformin ತಗೋಬಹುದಾ?", ist(d, "15:05"),
                answer=[AIMessage(content="", tool_calls=[{"name": "add_question_for_doctor", "id": "q1",
                                                           "args": {"question": "Is it safe to take Metformin while breastfeeding?"}}]),
                        reply("ಈ ಪ್ರಶ್ನೆಯನ್ನು ನಿಮ್ಮ ವೈದ್ಯರಿಗಾಗಿ ಬರೆದಿಟ್ಟಿದ್ದೇನೆ. ಅಲ್ಲಿಯವರೆಗೆ ನಿಮ್ಮ ಯೋಜನೆಯಂತೆ ಔಷಧಿ ತೆಗೆದುಕೊಳ್ಳಿ.",
                              "I have noted this question for your doctor. Until then, keep taking your medicines as in your plan.")])  # fmt: skip
        for mother_id, phone in ((ramya, R), (pooja, P)):
            if not (mother_id == pooja and d in (day(3), day(2))):
                remind(mother_id, ist(d, "18:00"))
                say(phone, "1", ist(d, "18:40"))  # "Good"
            remind(mother_id, ist(d, "20:00"))
        d += timedelta(days=1)

    # -- today: Pooja takes her report along; Ramya has a fever and no one has opened it yet
    morning = min(now - timedelta(hours=3), ist(today, "11:00"))
    say(P, "REPORT", morning)
    say(P, "SHARE", morning + timedelta(minutes=1))
    say(P, "1 2 4 5", morning + timedelta(minutes=2))
    say(R, "ಜ್ವರ ಬಂದಿದೆ, ಮೈ ಕೈ ನೋವು", now - timedelta(minutes=40),
        symptoms=[found("fever", "fever", "ಜ್ವರ ಬಂದಿದೆ"), found("other", "body ache", "ಮೈ ಕೈ ನೋವು")])  # fmt: skip


def seed_history(today: date | None = None) -> None:
    """Run `build` against the app with Gemini replaced. The server must be stopped."""
    import app.agent.graph as graph
    import app.pipelines.extract as extract
    from app.main import app

    fake = Scripted()
    saved = graph.get_chat_model, extract.get_chat_model
    graph.get_chat_model = extract.get_chat_model = lambda **_: fake  # type: ignore[assignment]
    try:
        with TestClient(app) as client:
            now = datetime.now(IST)
            build(client, fake, today or now.date(), now)
    finally:
        graph.get_chat_model, extract.get_chat_model = saved
    with Session(get_engine()) as session:
        for mother in session.exec(select(Mother).where(col(Mother.phone).in_(["+910000000013", "+910000000015"]))):
            print(f"Added {mother.name} ({mother.phone}) with a week of history, status={MotherStatus(mother.status).value}")
