"""Safety engine: fixed rules, negation, mother vs baby, keyword backup, clarifying
questions, alerts to chosen contacts only, and the "always send" rule.
Gemini is faked: the rules are tested on what extraction returns."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlmodel import Session, col, select

from app.agent import replies
from app.agent.commands import Command, parse_command
from app.models import Alert, AlertLevel, Consent, Direction, Message, MessageKind, Mother, MotherStatus, Observation, utcnow
from app.pipelines.extract import ExtractedObservation
from app.safety.redflags import (
    HERE,
    LEVELS,
    assess,
    find_keywords,
    keywordbook,
    rule_for,
    rulebook,
)
from data.synthetic.seed import LAKSHMI_PHONE
from tests.conftest import FakeChatModel

RAVI = "+910000000002"  # Lakshmi's chosen contact (synthetic)


def obs(code: str, *, severity: str = "unknown", subject: str = "mother", negated: bool = False,
        quote: str = "", symptom: str | None = None) -> dict[str, Any]:  # fmt: skip
    return {"code": code, "severity": severity, "subject": subject, "negated": negated,
            "quote": quote, "symptom": symptom or code}  # fmt: skip


def extracted(code: str, **kw: Any) -> ExtractedObservation:
    data = obs(code, **kw)
    return ExtractedObservation(symptom=data["symptom"], code=code, subject=data["subject"],  # type: ignore[arg-type]
                                negated=data["negated"], severity=data["severity"],  # type: ignore[arg-type]
                                confidence=0.9, quote=data["quote"] or code)  # fmt: skip


# ---------------------------------------------------------------- the rule file


def test_every_rule_can_fire() -> None:
    """No rule is shadowed by an earlier one (first match wins)."""
    for rule in rulebook().rules:
        reachable = any(
            rule_for(code, sev) == rule for code in rule.codes for sev in ("mild", "moderate", "severe", "unknown")
        )
        assert reachable, f"{rule.id} can never fire"


def test_rule_file_is_labelled_and_cites_sources() -> None:
    assert "WHO" in rulebook().label and "pending clinician review" in rulebook().label
    text = (HERE / "rules.yaml").read_text()
    assert "(MCP) card" in text and "do not catch every emergency" in text


@pytest.mark.parametrize(
    ("code", "severity", "level"),
    [
        ("heavy_bleeding", "unknown", "emergency"),
        ("bleeding", "severe", "emergency"),
        ("bleeding", "unknown", "unclear"),
        ("bleeding", "mild", "monitor"),
        ("seizure", "unknown", "emergency"),
        ("breathing_difficulty", "mild", "emergency"),
        ("headache", "severe", "emergency"),
        ("headache", "unknown", "unclear"),
        ("blurred_vision", "unknown", "emergency"),
        ("self_harm_thoughts", "unknown", "emergency"),
        ("fever", "mild", "urgent"),
        ("wound_problem", "unknown", "urgent"),
        ("stitch_pain", "severe", "urgent"),
        ("stitch_pain", "moderate", "monitor"),
        ("leg_pain_swelling", "unknown", "urgent"),
        ("low_mood", "severe", "urgent"),
        ("low_mood", "mild", "monitor"),
        ("tiredness", "severe", "monitor"),
        ("other", "unknown", "monitor"),
    ],
)
def test_levels(code: str, severity: str, level: str) -> None:
    assert assess([obs(code, severity=severity)], "").level == level


def test_highest_level_wins() -> None:
    a = assess([obs("tiredness"), obs("fever"), obs("heavy_bleeding"), obs("headache")], "")
    assert a.level == "emergency" and [f.rule_id for f in a.top] == ["M-BLEED-HEAVY"]


def test_self_harm_adds_helpline() -> None:
    a = assess([obs("self_harm_thoughts")], "")
    assert a.top[0].extra == "mental_health"
    assert "14416" in rulebook().extra["mental_health"]["en"]


# ---------------------------------------------------------------- negation and subject


def test_negated_observation_never_fires() -> None:
    assert assess([obs("fever", negated=True)], "jvara illa").level is None
    assert assess([obs("heavy_bleeding", negated=True)], "no bleeding").level is None


@pytest.mark.parametrize(
    ("text", "topic", "negated"),
    [
        ("jvara illa", "fever", True),
        ("ಜ್ವರ ಇಲ್ಲ", "fever", True),
        ("ಜ್ವರವಿಲ್ಲ", "fever", True),  # joined negation
        ("jvaravilla", "fever", True),
        ("no fever", "fever", True),
        ("I do not have fever", "fever", True),
        ("fever since night", "fever", False),
        ("jwara bandide", "fever", False),
        ("ತುಂಬಾ ರಕ್ತಸ್ರಾವ ಆಗ್ತಿದೆ", "bleeding", False),
        ("rakta tumba hogtide", "bleeding", False),
        ("baby is breathing fine", "breathing", True),  # reassurance in the same clause
        ("usiru kattide", "breathing", False),
        ("breathing stopped", "breathing", False),  # "stopped" is NOT a negation
    ],
)
def test_keyword_negation(text: str, topic: str, negated: bool) -> None:
    hits = {h.topic: h.negated for h in find_keywords(text)}
    assert hits.get(topic) is negated, hits


def test_negation_stays_in_its_clause() -> None:
    hits = {h.topic: h.negated for h in find_keywords("jvara illa, aadre rakta tumba hogtide")}
    assert hits == {"fever": True, "bleeding": False}
    hits = {h.topic: h.negated for h in find_keywords("no fever but bleeding a lot")}
    assert hits == {"fever": True, "bleeding": False}


def test_unclear_subject_is_treated_as_mother() -> None:
    assert assess([obs("fever", subject="unclear")], "").level == "urgent"


def test_baby_symptoms_are_set_aside() -> None:
    a = assess([obs("fever", subject="baby", quote="maguvige jvara")], "maguvige jvara ide")
    assert a.level is None and len(a.baby) == 1  # keyword "jvara" is covered by the extraction


def test_everyday_words_trigger_nothing() -> None:
    for text in ["which tablet at night?", "is my blood test due", "feeling fit today", "thank you"]:
        assert assess([], text).level is None, text


# ---------------------------------------------------------------- keyword backup


def test_keyword_missed_by_extraction_is_unclear_never_nothing() -> None:
    a = assess([], "ತುಂಬಾ ರಕ್ತಸ್ರಾವ ಆಗ್ತಿದೆ")
    assert a.level == "unclear" and a.ask == "bleeding"
    assert a.findings[0].source == "keyword"


def test_keyword_when_extraction_failed_is_unclear() -> None:
    a = assess([], "jvara bandide", extraction_failed=True)
    assert a.level == "unclear" and a.findings[0].rule_id == "KW-FEVER"


def test_keyword_covered_by_extraction_adds_nothing() -> None:
    a = assess([obs("fever", negated=True)], "jvara illa")
    assert a.level is None and a.findings == []


def test_second_unclear_on_same_topic_escalates() -> None:
    a = assess([obs("bleeding", severity="unknown")], "rakta ide", pending_ask="bleeding")
    assert a.level == "urgent" and a.top[0].rule_id == "ESCALATE-BLEEDING"


# ---------------------------------------------------------------- Kannada commands


@pytest.mark.parametrize(
    ("word", "command"),
    [("ಸಹಾಯ", Command.HELP), ("Virama!", Command.PAUSE), ("munduvarisi", Command.RESUME),
     ("ನಿಲ್ಲಿಸಿ", Command.STOP), ("varadi", Command.REPORT), ("ಹಂಚಿಕೊಳ್ಳಿ", Command.SHARE),
     ("ಸಹಾಯ ಬೇಕು", None)],
)  # fmt: skip
def test_kannada_commands(word: str, command: Command | None) -> None:
    assert parse_command(word) == command


def test_command_words_are_not_danger_keywords() -> None:
    for words in [w for w, _ in keywordbook().commands.items()]:
        assert find_keywords(words) == []


# ---------------------------------------------------------------- through the graph


def _send(client: TestClient, text: str, phone: str = LAKSHMI_PHONE) -> None:
    assert client.post("/simulator/send", data={"phone": phone, "text": text}).status_code == 202


def _last_reply(session: Session, phone: str = LAKSHMI_PHONE) -> Message:
    return session.exec(
        select(Message).where(Message.phone == phone, Message.direction == Direction.outbound)
        .order_by(col(Message.id).desc())
    ).first()  # type: ignore[return-value]


def _alerts(session: Session) -> list[Alert]:
    return list(session.exec(select(Alert).order_by(col(Alert.id))).all())


def test_kannada_heavy_bleeding_is_an_emergency(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    """Phase 5 done-when, part 1."""
    fake_llm.extraction = [extracted("heavy_bleeding", severity="severe", quote="ತುಂಬಾ ರಕ್ತಸ್ರಾವ ಆಗ್ತಿದೆ",
                                     symptom="heavy bleeding")]  # fmt: skip
    _send(client, "ಬೆಳಿಗ್ಗೆಯಿಂದ ತುಂಬಾ ರಕ್ತಸ್ರಾವ ಆಗ್ತಿದೆ")

    reply = _last_reply(session)
    assert reply.kind == MessageKind.safety
    assert "108" in reply.body and "Heavy bleeding" in reply.body and "Ravi (synthetic)" in reply.body
    assert fake_llm.agent_inputs == []  # the model did not answer or decide anything

    (alert,) = _alerts(session)
    assert (alert.level, alert.rule_id) == (AlertLevel.emergency, "M-BLEED-HEAVY")
    assert alert.observation_id is not None and alert.notified[0]["phone"] == RAVI

    to_ravi = _last_reply(session, RAVI)
    assert to_ravi.kind == MessageKind.safety and "Lakshmi" in to_ravi.body and "call 108 now" in to_ravi.body


def test_no_fever_triggers_nothing(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    """Phase 5 done-when, part 2."""
    fake_llm.extraction = [extracted("fever", negated=True, quote="jvara illa")]
    fake_llm.agent_responses = [AIMessage(content="ಸರಿ.\n\nOK, good to hear.")]
    _send(client, "jvara illa")
    assert _alerts(session) == []
    assert _last_reply(session).kind == MessageKind.reply
    assert _last_reply(session, RAVI) is None


def test_safety_reply_goes_out_even_when_paused(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    _send(client, "PAUSE")
    assert session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one().status == MotherStatus.paused
    fake_llm.extraction = [extracted("seizure", quote="fits bantu")]
    _send(client, "fits bantu")
    assert _last_reply(session).kind == MessageKind.safety and "108" in _last_reply(session).body


def test_alerts_go_only_to_contacts_she_chose(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    consent = session.exec(select(Consent)).one()
    consent.revoked_at = utcnow()
    session.add(consent)
    session.commit()

    fake_llm.extraction = [extracted("fever", quote="jvara bandide")]
    _send(client, "jvara bandide")
    assert _last_reply(session).kind == MessageKind.safety
    assert "We have also told" not in _last_reply(session).body
    assert _last_reply(session, RAVI) is None
    assert _alerts(session)[0].notified == []  # still on the dashboard for the health worker


def test_clarifying_question_then_answer(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    fake_llm.extraction = []  # extraction misses it; the keyword backup catches it
    _send(client, "rakta barthide")
    reply = _last_reply(session)
    assert reply.kind == MessageKind.safety and "soaked in less than an hour" in reply.body
    (alert,) = _alerts(session)
    assert (alert.level, alert.rule_id) == (AlertLevel.unclear, "KW-BLEEDING")
    keyword_obs = session.get(Observation, alert.observation_id)
    assert keyword_obs is not None and keyword_obs.source == "keyword"

    fake_llm.extraction = [extracted("heavy_bleeding", severity="severe", quote="haudu, tumba")]
    _send(client, "haudu, tumba")
    assert "We just asked her" in fake_llm.extraction_inputs[-1][0].content  # context reached extraction
    assert _alerts(session)[-1].level == AlertLevel.emergency


def test_unclear_twice_escalates_to_urgent(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    fake_llm.extraction = [extracted("bleeding", quote="rakta ide")]
    _send(client, "rakta ide")
    assert _alerts(session)[-1].level == AlertLevel.unclear
    _send(client, "gottilla, rakta ide")
    assert (_alerts(session)[-1].level, _alerts(session)[-1].rule_id) == (AlertLevel.urgent, "ESCALATE-BLEEDING")
    assert "needs a check today" in _last_reply(session).body


def test_baby_symptom_gets_fixed_reply_and_flag(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.extraction = [extracted("fever", subject="baby", quote="maguvige jvara", symptom="baby fever")]
    _send(client, "maguvige jvara ide")
    assert _last_reply(session).body == replies.BABY_CONCERN
    (alert,) = _alerts(session)
    assert alert.rule_id == "BABY-FLAG" and "v2" in alert.reason
    assert _last_reply(session, RAVI) is None and fake_llm.agent_inputs == []


def test_extraction_outage_with_danger_keyword_still_asks(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.fail_extraction = True
    _send(client, "usiru kattide")
    assert _last_reply(session).kind == MessageKind.safety
    assert _alerts(session)[0].rule_id == "KW-BREATHING"


def test_symptom_logged_by_agent_goes_through_the_rules(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.extraction = []  # extraction missed it, no keyword either
    call = {"name": "log_observations", "id": "c1", "args": {"observations": [
        {"symptom": "fever", "code": "fever", "subject": "mother", "quote": "maige bisi"}]}}  # fmt: skip
    fake_llm.agent_responses = [AIMessage(content="", tool_calls=[call]),
                                AIMessage(content="Noted your fever. Rest well.")]  # fmt: skip
    _send(client, "maige bisi ide")
    reply = _last_reply(session)
    assert reply.kind == MessageKind.safety and "needs a check today" in reply.body
    assert "Rest well" not in reply.body
    assert _alerts(session)[0].rule_id == "M-FEVER"


def test_flag_for_health_worker_tool(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    call = {"name": "flag_for_health_worker", "id": "c1",
            "args": {"reason": "No transport to the hospital for the stitch check"}}  # fmt: skip
    fake_llm.agent_responses = [AIMessage(content="", tool_calls=[call]),
                                AIMessage(content="A health worker will contact you.")]  # fmt: skip
    _send(client, "hospital ge hogoke vehicle illa")
    (alert,) = _alerts(session)
    assert (alert.level, alert.rule_id) == (AlertLevel.monitor, "AGENT-FLAG")
    assert _last_reply(session).body == "A health worker will contact you."



def test_flag_reason_never_names_a_condition(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    from app.agent.tools import plain_reason

    assert plain_reason("No transport to the hospital") == "No transport to the hospital"
    assert plain_reason("She cries a lot and does not want to talk (possible postpartum depression).") == \
        "She cries a lot and does not want to talk."  # fmt: skip
    assert plain_reason("Signs of infection at the wound", "stitches smell bad") == \
        'Aaroh flagged her message for a follow-up. Her words: "stitches smell bad"'  # fmt: skip

    call = {"name": "flag_for_health_worker", "id": "c1", "args": {"reason": "Likely PPD, needs screening"}}
    fake_llm.agent_responses = [AIMessage(content="", tool_calls=[call]), AIMessage(content="I have told your health worker.")]
    _send(client, "yaarigu maatadoke ishta illa")
    (alert,) = _alerts(session)
    assert alert.reason == 'Aaroh flagged her message for a follow-up. Her words: "yaarigu maatadoke ishta illa"'

def test_timeline_shows_alerts_and_rule_label(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.extraction = [extracted("fever", quote="jvara")]
    _send(client, "jvara bandide")
    page = client.get("/timeline", params={"phone": LAKSHMI_PHONE}).text
    assert "M-FEVER" in page and "pending clinician review" in page and "do not catch every emergency" in page


def test_levels_constant_is_ordered() -> None:
    assert LEVELS == ("monitor", "unclear", "urgent", "emergency")


# ---------------------------------------------------------------- low mood: helpline + dashboard


def test_low_mood_gets_helpline_and_dashboard_alert(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.extraction = [extracted("low_mood", quote="avaga avaga alabeku anisutte")]
    fake_llm.agent_responses = [AIMessage(content="ಕೇಳಿ ಬೇಸರವಾಯಿತು.\n\nI am sorry you feel this way.")]
    _send(client, "avaga avaga alabeku anisutte")

    texts = [m for m in _outbound(session) if not m.attachment]
    reply = texts[-1]
    assert reply.kind == MessageKind.reply  # the agent still answers
    assert reply.body.startswith("ಕೇಳಿ ಬೇಸರವಾಯಿತು.") and rulebook().extra["mental_health"]["en"] in reply.body
    assert reply.body.count("14416") == 2  # Kannada and English, once each

    (alert,) = _alerts(session)
    assert (alert.level, alert.rule_id, alert.notified) == (AlertLevel.monitor, "M-MOOD", [])
    assert _last_reply(session, RAVI) is None  # her contacts are not told
    assert "avaga avaga alabeku" in client.get("/dashboard").text


def _outbound(session: Session, phone: str = LAKSHMI_PHONE) -> list[Message]:
    return list(session.exec(
        select(Message).where(Message.phone == phone, Message.direction == Direction.outbound).order_by(col(Message.id))
    ).all())  # fmt: skip


def test_helpline_is_not_doubled_on_an_urgent_reply(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.extraction = [extracted("fever", quote="jvara ide"), extracted("low_mood", quote="tumba bejaru")]
    _send(client, "jvara ide, tumba bejaru")
    reply = next(m for m in reversed(_outbound(session)) if not m.attachment)
    assert reply.kind == MessageKind.safety and reply.body.count("14416") == 2
    assert sorted(a.rule_id or "" for a in _alerts(session)) == ["M-FEVER", "M-MOOD"]


def test_low_mood_helpline_survives_an_agent_outage(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.extraction = [extracted("low_mood", quote="yaaru help maadalla")]
    fake_llm.fail_agent = True
    _send(client, "yaaru help maadalla")
    body = next(m for m in reversed(_outbound(session)) if not m.attachment).body
    assert body.startswith(replies.AGENT_UNAVAILABLE) and "14416" in body


def test_flag_is_only_for_monitor_rules() -> None:
    flagged = [r for r in rulebook().rules if r.flag]
    assert flagged and all(r.level == "monitor" for r in flagged)
