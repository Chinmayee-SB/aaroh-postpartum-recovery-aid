"""Conversation graph, tools and timeline, with the fake Gemini from conftest."""

import json

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from sqlmodel import Session, col, select

from app.agent import replies
from app.agent.tools import (
    NO_VERIFIED_PLAN,
    add_question_for_doctor,
    get_medications,
    update_preferences,
)
from app.models import (
    AuditLog,
    CarePlan,
    DoctorQuestion,
    Message,
    Mother,
    Observation,
    PlanStatus,
    Subject,
)
from app.pipelines.extract import ExtractedObservation
from data.synthetic.seed import LAKSHMI_PHONE
from tests.conftest import FakeChatModel


def _say(client: TestClient, text: str) -> None:
    r = client.post("/simulator/send", data={"phone": LAKSHMI_PHONE, "text": text})
    assert r.status_code == 202


def _last_reply(session: Session) -> Message:
    return session.exec(select(Message).order_by(col(Message.id).desc())).first()  # type: ignore[return-value]


def _cfg(mother: Mother, message_id: int | None = None) -> dict:
    return {"configurable": {"mother_id": mother.id, "message_id": message_id}}


def _tool_call(name: str, args: dict | None = None, call_id: str = "call_1") -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args or {}, "id": call_id}])


# ---------------------------------------------------------------- tools


def test_get_medications_marks_night_doses(lakshmi: Mother) -> None:
    data = json.loads(get_medications.invoke({}, config=_cfg(lakshmi)))
    night = {m["name"] for m in data["medications"] if any(t["slot"] == "night" for t in m["times"])}
    assert night == {
        "Iron and folic acid (IFA)",
        "Paracetamol 650 mg",
        "Amoxicillin + Clavulanic acid 625 mg",
    }


def test_tools_refuse_without_verified_plan(session: Session, lakshmi: Mother) -> None:
    plan = session.exec(select(CarePlan).where(CarePlan.mother_id == lakshmi.id)).one()
    plan.status = PlanStatus.draft
    session.add(plan)
    session.commit()

    assert get_medications.invoke({}, config=_cfg(lakshmi)) == NO_VERIFIED_PLAN


def test_every_tool_call_is_audited(session: Session, lakshmi: Mother) -> None:
    get_medications.invoke({}, config=_cfg(lakshmi))
    add_question_for_doctor.invoke({"question": "Can I eat papaya?"}, config=_cfg(lakshmi))

    actions = [a.action for a in session.exec(select(AuditLog).order_by(col(AuditLog.id))).all()]
    assert actions == ["tool.get_medications", "tool.add_question_for_doctor"]
    assert session.exec(select(DoctorQuestion)).one().question == "Can I eat papaya?"


def test_update_preferences(session: Session, lakshmi: Mother) -> None:
    out = json.loads(update_preferences.invoke({"evening_reminder_time": "21:30"}, config=_cfg(lakshmi)))
    assert out == {"updated": {"evening_reminder_time": "21:30"}}
    session.refresh(lakshmi)
    assert lakshmi.evening_reminder_time.strftime("%H:%M") == "21:30"

    bad = json.loads(update_preferences.invoke({"morning_reminder_time": "8 am"}, config=_cfg(lakshmi)))
    assert "error" in bad
    session.refresh(lakshmi)
    assert lakshmi.morning_reminder_time.strftime("%H:%M") == "08:00"  # unchanged


# ---------------------------------------------------------------- graph


def test_night_tablet_question_answered_from_plan(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    answer = "ರಾತ್ರಿ 8 ಗಂಟೆಗೆ: IFA...\n\nAt 8 PM: Iron and folic acid (IFA), Paracetamol 650 mg, Amoxicillin..."
    fake_llm.agent_responses = [_tool_call("get_medications"), AIMessage(content=answer)]

    _say(client, "which tablet at night?")

    assert _last_reply(session).body == answer
    # The model's second call saw the real tool output from her verified plan.
    tool_msgs = [m for m in fake_llm.agent_inputs[1] if isinstance(m, ToolMessage)]
    assert "Iron and folic acid (IFA)" in tool_msgs[0].content
    assert session.exec(select(AuditLog).where(AuditLog.action == "tool.get_medications")).first()


def test_symptom_lands_on_timeline(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    fake_llm.extraction = [
        ExtractedObservation(
            symptom="stitch pain", subject="mother", negated=False,
            severity="unknown", confidence=0.95, quote="stitches hurt since morning",
        )
    ]
    fake_llm.agent_responses = [AIMessage(content="ಕ್ಷಮಿಸಿ...\n\nI'm sorry your stitches hurt.")]

    _say(client, "stitches hurt since morning")

    obs = session.exec(select(Observation)).one()
    assert (obs.symptom, obs.subject, obs.source) == ("stitch pain", Subject.mother, "extraction")
    assert obs.message_id is not None
    # The agent is told it is already logged, so it does not log it twice.
    system_prompt = fake_llm.agent_inputs[0][0].content
    assert "stitch pain (mother)" in system_prompt

    page = client.get("/timeline", params={"phone": LAKSHMI_PHONE}).text
    assert "stitch pain" in page and "stitches hurt since morning" in page


def test_extraction_failure_still_answers(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    fake_llm.fail_extraction = True
    fake_llm.agent_responses = [AIMessage(content="ok\n\nok")]

    _say(client, "stitches hurt")

    assert session.exec(select(Observation)).all() == []
    assert _last_reply(session).body == "ok\n\nok"


def test_agent_outage_sends_fixed_reply(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    fake_llm.fail_agent = True
    _say(client, "which tablet at night?")
    assert _last_reply(session).body == replies.AGENT_UNAVAILABLE


def test_policy_blocks_dismissive_reply(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    fake_llm.agent_responses = [AIMessage(content="ಚಿಂತಿಸಬೇಡಿ\n\nThis is normal, nothing to worry about.")]

    _say(client, "my stitches hurt")

    assert _last_reply(session).body == replies.POLICY_FALLBACK
    blocked = session.exec(select(AuditLog).where(AuditLog.action == "policy.blocked")).one()
    assert "dismissive" in blocked.detail["rules"]


def test_memory_carries_across_turns(client: TestClient, fake_llm: FakeChatModel) -> None:
    fake_llm.agent_responses = [AIMessage(content="first\n\nfirst"), AIMessage(content="second\n\nsecond")]

    _say(client, "hello")
    _say(client, "and again")

    second_turn = fake_llm.agent_inputs[1]
    humans = [m.content for m in second_turn if isinstance(m, HumanMessage)]
    assert humans == ["hello", "and again"]
    assert any(isinstance(m, AIMessage) and m.content == "first\n\nfirst" for m in second_turn)


def test_tool_loop_is_capped(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    # A model that keeps calling tools forever is stopped and gets the fallback.
    fake_llm.agent_responses = [_tool_call("get_appointments", call_id=f"c{i}") for i in range(5)]

    _say(client, "when is my check-up?")

    assert len(fake_llm.agent_inputs) == 5
    assert _last_reply(session).body == replies.POLICY_FALLBACK


def test_verified_plan_is_in_prompt_so_one_call_answers(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.agent_responses = [AIMessage(content="ರಾತ್ರಿ...\n\nAt 8 PM: IFA, Paracetamol, Amoxicillin.")]

    _say(client, "which tablet at night?")

    assert len(fake_llm.agent_inputs) == 1  # no tool round-trip needed
    system_prompt = fake_llm.agent_inputs[0][0].content
    assert "Iron and folic acid (IFA)" in system_prompt and '"slot": "night"' in system_prompt
    assert "plan answers:\nNO VERIFIED PLAN" not in system_prompt


def test_unverified_plan_never_reaches_prompt(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    plan = session.exec(select(CarePlan)).one()
    plan.status = PlanStatus.draft
    session.add(plan)
    session.commit()
    fake_llm.agent_responses = [AIMessage(content="ok\n\nok")]

    _say(client, "which tablet at night?")

    system_prompt = fake_llm.agent_inputs[0][0].content
    assert "plan answers:\nNO VERIFIED PLAN" in system_prompt
    assert "Iron and folic acid" not in system_prompt
