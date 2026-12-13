"""Support when she feels low: call offer, calm voice note, small steps. Fixed content
only; the model never writes any of it. No test reaches Gemini or Meta."""

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlmodel import Session, col, select

from app.agent import replies
from app.channels.base import OutgoingMessage
from app.channels.whatsapp import WhatsAppChannel
from app.models import Alert, AlertLevel, Direction, Message, MessageKind, Mother, ScheduledSend, utcnow
from app.scheduling import scheduler
from app.scheduling.policies import MotherView, apply_daily_limit, due_messages
from app.support.mood import CALM_VOICE, CALM_VOICE_WEB, SUPPORT_DAYS, tip_for
from data.synthetic.seed import LAKSHMI_PHONE
from tests.conftest import FakeChatModel
from tests.test_safety import RAVI, extracted

IST = ZoneInfo("Asia/Kolkata")


def _send(client: TestClient, text: str) -> None:
    assert client.post("/simulator/send", data={"phone": LAKSHMI_PHONE, "text": text}).status_code == 202


def _out(session: Session, phone: str = LAKSHMI_PHONE) -> list[Message]:
    session.expire_all()
    return list(session.exec(
        select(Message).where(Message.phone == phone, Message.direction == Direction.outbound).order_by(col(Message.id))
    ).all())  # fmt: skip


def _lakshmi(session: Session) -> Mother:
    session.expire_all()
    return session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one()


def _feel_low(client: TestClient, fake_llm: FakeChatModel, words: str = "yaaru help maadalla, saakagide") -> None:
    fake_llm.extraction = [extracted("low_mood", quote=words)]
    fake_llm.agent_responses = [AIMessage(content="ಕೇಳಿ ಬೇಸರವಾಯಿತು.\n\nI am sorry it feels so hard.")]
    _send(client, words)


def test_low_mood_gets_call_offer_and_voice_note(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    _feel_low(client, fake_llm)
    *_, text, voice = _out(session)
    assert replies.CALL_OFFER in text.body and replies.CALM_VOICE_INTRO in text.body and "14416" in text.body
    assert (voice.media_type, voice.attachment, voice.body) == ("audio/ogg", CALM_VOICE.name, "")
    mother = _lakshmi(session)
    assert mother.pending_action == "call_offer" and mother.support_from is not None
    assert _out(session, RAVI) == []  # her family is not told (v2: family support circle)

    played = client.get(f"/support/{CALM_VOICE.name}")
    assert played.status_code == 200 and played.headers["content-type"] == "audio/ogg"
    web = client.get(f"/support/{CALM_VOICE_WEB.name}")  # the copy Safari can play in the simulator
    assert web.status_code == 200 and web.headers["content-type"] == "audio/mp4"
    assert client.get("/support/other.ogg").status_code == 404
    assert client.get("/support/..%2Fmood.py").status_code == 404


def test_voice_note_at_most_once_a_day(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    _feel_low(client, fake_llm)
    _send(client, "no")  # declines the call; the offer lapses
    _feel_low(client, fake_llm, "innu bejaru")
    assert sum(1 for m in _out(session) if m.attachment == CALM_VOICE.name) == 1
    assert replies.CALM_VOICE_AGAIN in _out(session)[-1].body  # she is pointed back to it instead


def test_one_asks_for_a_call(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    _feel_low(client, fake_llm)
    calls_before = fake_llm.extraction_calls
    _send(client, "1")
    assert _out(session)[-1].body == replies.CALL_REQUESTED
    assert fake_llm.extraction_calls == calls_before  # read by code, not the model
    call = session.exec(select(Alert).where(Alert.rule_id == "CALL-REQUEST")).one()
    assert call.level == AlertLevel.urgent and "Call requested" in call.reason
    assert "Call requested" in client.get("/dashboard").text
    assert _lakshmi(session).pending_action is None

    _feel_low(client, fake_llm, "matte bejaru")  # a call is already on its way: no second offer
    assert replies.CALL_OFFER not in [m for m in _out(session) if not m.attachment][-1].body


def test_anything_else_lapses_the_offer(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    _feel_low(client, fake_llm)
    fake_llm.extraction = []
    fake_llm.agent_responses = [AIMessage(content="ರಾತ್ರಿ 8 ಕ್ಕೆ.\n\nAt 8 PM.")]
    _send(client, "which tablet at night?")
    assert _out(session)[-1].body.startswith("ರಾತ್ರಿ 8 ಕ್ಕೆ.")  # answered as usual, no nagging
    assert replies.CALL_OFFER not in _out(session)[-1].body
    assert _lakshmi(session).pending_action is None
    assert session.exec(select(Alert).where(Alert.rule_id == "CALL-REQUEST")).first() is None


def test_self_harm_gets_the_emergency_reply_only(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    fake_llm.extraction = [extracted("self_harm_thoughts", quote="saayabeku anisutte")]
    _send(client, "saayabeku anisutte")
    out = _out(session)
    assert out[-1].kind == MessageKind.safety and "108" in out[-1].body and "14416" in out[-1].body
    assert replies.CALL_OFFER not in out[-1].body and not any(m.attachment for m in out)


def test_very_low_mood_urgent_reply_includes_the_offer(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    fake_llm.extraction = [extracted("low_mood", severity="severe", quote="tumba tumba bejaru")]
    _send(client, "tumba tumba bejaru")
    *_, text, voice = _out(session)
    assert text.kind == MessageKind.safety and replies.CALL_OFFER in text.body and voice.attachment == CALM_VOICE.name


# ---------------------------------------------------------------- small steps


def _view(support_from: date | None) -> MotherView:
    return MotherView("Lakshmi", time(8), time(20), False, None, 1, support_from)


def test_small_steps_run_for_the_days_after() -> None:
    start = date(2026, 12, 13)
    assert tip_for(start, start) is None  # not on the same day: she already got support
    assert [tip_for(start, start + timedelta(days=d)) is not None for d in range(1, SUPPORT_DAYS + 2)] == \
        [True] * SUPPORT_DAYS + [False]  # fmt: skip
    assert replies.SUPPORT_TIPS[0][1] in (tip_for(start, start + timedelta(days=1)) or "")

    at_11 = datetime(2026, 12, 14, 11, 0, tzinfo=IST)
    (tip,) = due_messages(_view(start), [], [], at_11, None)
    assert (tip.key, tip.kind) == ("support-2026-12-14", MessageKind.support)
    assert due_messages(_view(start), [], [], at_11.replace(hour=15), None) == []
    assert due_messages(_view(None), [], [], at_11, None) == []


def test_small_step_is_the_first_to_be_held(session: Session) -> None:
    at_11 = datetime(2026, 12, 14, 11, 0, tzinfo=IST)
    (tip,) = due_messages(_view(date(2026, 12, 13)), [], [], at_11, None)
    sent, held = apply_daily_limit([tip], sent_today=3, limit=3)
    assert sent == [] and held == [tip]


def test_scheduler_sends_the_small_step(session: Session, lakshmi: Mother) -> None:
    lakshmi.support_from = date(2026, 12, 13)
    session.add(lakshmi)
    session.commit()
    session.add(Message(phone=LAKSHMI_PHONE, direction=Direction.inbound, channel="simulator", body="hi",
                        created_at=utcnow() - timedelta(minutes=5)))  # fmt: skip
    session.commit()
    results = scheduler.tick(datetime(2026, 12, 14, 11, 0, tzinfo=IST))
    assert {"mother_id": lakshmi.id, "key": "support-2026-12-14", "result": "sent"} in results
    assert session.exec(select(ScheduledSend).where(ScheduledSend.key == "support-2026-12-14")).one().status == "sent"


def test_whatsapp_sends_the_voice_note_as_audio(engine: Any, session: Session, whatsapp: list[dict[str, Any]]) -> None:
    session.add(Message(phone="+919999900001", direction=Direction.inbound, channel="whatsapp", body="hi",
                        created_at=utcnow() - timedelta(minutes=5)))  # fmt: skip
    session.commit()
    WhatsAppChannel().send(OutgoingMessage(phone="+919999900001", text="", audio=CALM_VOICE))
    uploaded, sent = whatsapp
    assert uploaded == {"uploaded": CALM_VOICE.name, "mime": "audio/ogg"}
    assert sent["type"] == "audio" and sent["audio"] == {"id": "media-fake"}


# ---------------------------------------------------------------- everyday symptoms


def _say_symptom(client: TestClient, fake_llm: FakeChatModel, words: str = "bennu novu, vomit aaytu") -> None:
    fake_llm.extraction = [extracted("other", quote="bennu novu", symptom="back pain"), extracted("constipation", quote="vomit")]
    fake_llm.agent_responses = [AIMessage(content="ಬೆನ್ನು ನೋವು ಕಷ್ಟ.\n\nBack pain and vomiting together must be tiring.")]
    _send(client, words)


def test_everyday_symptom_is_noted_with_a_call_offer(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    _say_symptom(client, fake_llm)
    reply = _out(session)[-1].body
    assert reply.startswith("ಬೆನ್ನು ನೋವು ಕಷ್ಟ.") and reply.rstrip().endswith(replies.SYMPTOM_NOTED_CALL)
    assert _lakshmi(session).pending_action == "call_offer"
    assert session.exec(select(Alert)).first() is None  # noted, not an alert: nothing is claimed that did not happen
    system = fake_llm.agent_inputs[-1][0].content
    assert replies.SYMPTOM_NOTED_CALL in system  # the agent is told not to repeat it

    _send(client, "1")
    assert _out(session)[-1].body == replies.CALL_REQUESTED
    call = session.exec(select(Alert).where(Alert.rule_id == "CALL-REQUEST")).one()
    assert call.level == AlertLevel.urgent and "back pain, constipation" in call.reason.lower()

    _say_symptom(client, fake_llm, "innu bennu novu")  # a call is already coming: noted only
    assert _out(session)[-1].body.rstrip().endswith(replies.SYMPTOM_NOTED)


def test_symptom_during_a_checkin_makes_one_mean_call(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    mother = _lakshmi(session)
    mother.checkin_pending_at = utcnow()
    session.add(mother)
    session.commit()
    _say_symptom(client, fake_llm)  # her own words close the check-in, so "1" cannot be read two ways
    mother = _lakshmi(session)
    assert mother.checkin_pending_at is None and mother.pending_action == "call_offer"
    _send(client, "1")
    assert _out(session)[-1].body == replies.CALL_REQUESTED
