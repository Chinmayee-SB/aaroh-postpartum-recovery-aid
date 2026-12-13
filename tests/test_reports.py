"""Phase 7: the one-page report, REPORT, SHARE (her doctor's copy holds only the parts
she picked) and the dashboard. WhatsApp is faked; no test reaches Meta or Gemini."""

import re
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlmodel import Session, col, select

from app.agent import replies
from app.config import get_settings
from app.models import (
    Alert,
    AlertLevel,
    AlertStatus,
    AuditLog,
    Consent,
    Direction,
    DoctorQuestion,
    Message,
    Mother,
    Observation,
)
from app.reports import sharing
from app.reports.report import CATEGORIES, render_html, render_pdf, report_data
from data.synthetic.seed import LAKSHMI_PHONE
from tests.conftest import FakeChatModel

# One unmistakable marker per category, so a test can tell exactly what a page shows.
MARKERS = {
    "medications": "Iron and folic acid",
    "symptoms": "Heavy bleeding",
    "mood": "Feeling low",
    "appointments": "Check-up visits",
    "questions": "Can I eat papaya",
}


@pytest.fixture
def history(session: Session, lakshmi: Mother) -> Mother:
    """A few days of synthetic history for Lakshmi."""
    assert lakshmi.id is not None
    session.add(Observation(mother_id=lakshmi.id, symptom="Heavy bleeding", code="heavy_bleeding", quote="lots of blood"))
    session.add(Observation(mother_id=lakshmi.id, symptom="Feeling low", code="low_mood", quote="I feel sad"))
    session.add(DoctorQuestion(mother_id=lakshmi.id, question="Can I eat papaya?"))
    session.commit()
    return lakshmi


def _send(client: TestClient, text: str) -> Message:
    assert client.post("/simulator/send", data={"phone": LAKSHMI_PHONE, "text": text}).status_code == 202
    from app.db import get_engine

    with Session(get_engine()) as s:
        return s.exec(
            select(Message).where(Message.phone == LAKSHMI_PHONE, Message.direction == Direction.outbound)
            .order_by(col(Message.id).desc())
        ).first()  # fmt: skip


@pytest.fixture
def pdf_html(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The HTML of every PDF made, to check what each one shows."""
    import app.reports.report as report

    made: list[str] = []
    real = report.render_pdf

    def capture(html: str) -> bytes:
        made.append(html)
        return real(html)

    monkeypatch.setattr(report, "render_pdf", capture)
    return made


# ---------------------------------------------------------------- the report


def test_report_shows_only_chosen_categories(session: Session, history: Mother) -> None:
    html = render_html(report_data(session, history.id or 0, ["medications", "questions"]))
    assert MARKERS["medications"] in html and MARKERS["questions"] in html
    for hidden in ("symptoms", "mood", "appointments"):
        assert MARKERS[hidden] not in html, hidden


def test_mood_is_kept_out_of_symptoms(session: Session, history: Mother) -> None:
    html = render_html(report_data(session, history.id or 0, ["symptoms"]))
    assert MARKERS["symptoms"] in html and MARKERS["mood"] not in html


def test_unshared_category_is_never_read(session: Session, history: Mother) -> None:
    data = report_data(session, history.id or 0, ["appointments"])
    assert "appointments" in data
    assert not {"medications", "symptoms", "mood", "questions"} & data.keys()


def test_pdf_is_one_page_with_kannada_font(session: Session, history: Mother) -> None:
    from weasyprint import HTML

    html = render_html(report_data(session, history.id or 0, list(CATEGORIES)))
    assert render_pdf(html).startswith(b"%PDF")
    pdf = HTML(string=html).write_pdf(uncompressed_pdf=True)  # readable, to inspect
    assert b"Noto-Sans-Kannada" in pdf  # Kannada text uses the embedded Kannada font
    assert len(re.findall(rb"/Type\s*/Page[^s]", pdf)) == 1


# ---------------------------------------------------------------- REPORT


def test_report_command_returns_the_pdf(client: TestClient, session: Session) -> None:
    out = _send(client, "REPORT")
    assert out.body == replies.REPORT_READY and out.media_type == "application/pdf"
    path = get_settings().reports_dir / out.attachment
    assert path.read_bytes().startswith(b"%PDF")

    served = client.get(f"/reports/{out.attachment}")
    assert served.status_code == 200 and served.content.startswith(b"%PDF")
    assert served.headers["cache-control"] == "no-store"
    audit = session.exec(select(AuditLog).where(AuditLog.action == "report.generated")).one()
    assert audit.actor == "mother" and audit.detail["categories"] == list(CATEGORIES)


@pytest.mark.parametrize("name", ["../test.db", "x.pdf", "ABCDEF0123456789ABCDEF0123456789.pdf"])
def test_report_route_serves_only_report_files(client: TestClient, name: str) -> None:
    assert client.get(f"/reports/{name}").status_code == 404


def test_report_needs_a_verified_plan(client: TestClient, session: Session) -> None:
    session.add(Mother(phone="+910000000009", name="No plan (synthetic)"))
    session.commit()
    assert client.post("/simulator/send", data={"phone": "+910000000009", "text": "REPORT"}).status_code == 202
    out = session.exec(select(Message).where(Message.phone == "+910000000009",
                                             Message.direction == Direction.outbound)).one()  # fmt: skip
    assert out.body == replies.REPORT_NO_PLAN and out.attachment is None


def test_report_on_whatsapp_uploads_a_document(client: TestClient, whatsapp: list[dict[str, Any]]) -> None:
    from tests.test_whatsapp import _payload, _post, _text

    assert _post(client, _payload(_text("REPORT"))) == 200
    uploaded, sent = whatsapp
    assert uploaded["uploaded"].endswith(".pdf")
    assert sent["type"] == "document" and sent["document"]["id"] == "media-fake"
    assert sent["document"]["caption"] == replies.REPORT_READY


def test_agent_tool_sends_the_report(client: TestClient, fake_llm: FakeChatModel) -> None:
    fake_llm.agent_responses = [
        AIMessage(content="", tool_calls=[{"name": "generate_report", "args": {}, "id": "t1"}]),
        AIMessage(content="Sent your report."),
    ]
    _send(client, "can you send my summary please")
    from app.db import get_engine

    with Session(get_engine()) as s:
        outs = s.exec(select(Message).where(Message.direction == Direction.outbound).order_by(col(Message.id))).all()
    assert [o.media_type for o in outs] == ["application/pdf", None]
    assert outs[-1].body == "Sent your report."


# ---------------------------------------------------------------- SHARE


def test_share_sends_a_pdf_with_only_her_picks(client: TestClient, session: Session, history: Mother,
                                               pdf_html: list[str]) -> None:  # fmt: skip
    assert _send(client, "SHARE").body == replies.SHARE_CHOOSE
    out = _send(client, "1 5")
    assert out.media_type == "application/pdf" and (get_settings().reports_dir / out.attachment).is_file()
    assert "Medicines, Questions for the doctor" in out.body

    (html,) = pdf_html
    assert MARKERS["medications"] in html and MARKERS["questions"] in html
    for hidden in ("symptoms", "mood", "appointments"):
        assert MARKERS[hidden] not in html, hidden
    assert "chose to share only these parts" in html

    audit = session.exec(select(AuditLog).where(AuditLog.action == "report.generated")).one()
    assert audit.detail["purpose"] == "for her doctor" and audit.detail["categories"] == ["medications", "questions"]
    assert session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one().pending_action is None


def test_share_records_her_choice_on_her_consent(session: Session, lakshmi: Mother) -> None:
    sharing.start_share(session, lakshmi)
    sharing.handle_share_answer(session, lakshmi, "2")
    session.commit()
    consent = session.exec(select(Consent).where(Consent.mother_id == lakshmi.id)).one()  # seeded
    assert consent.share_with_doctor and consent.shared_categories == ["symptoms"]


@pytest.mark.parametrize(
    ("answer", "expected"),
    [("ALL", list(CATEGORIES)), ("೨, ೩", ["symptoms", "mood"]), ("4", ["appointments"]), ("no", []),
     ("what is this?", None), ("6", None)],
)  # fmt: skip
def test_share_answers(answer: str, expected: list[str] | None) -> None:
    assert sharing.parse_choice(answer) == expected


def test_share_no_makes_nothing(session: Session, lakshmi: Mother, pdf_html: list[str]) -> None:
    sharing.start_share(session, lakshmi)
    reply = sharing.handle_share_answer(session, lakshmi, "no")
    assert reply == replies.Reply(replies.SHARE_CANCELLED) and pdf_html == []
    assert lakshmi.pending_action is None


def test_other_words_keep_the_question_open(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    _send(client, "SHARE")
    fake_llm.agent_responses = [AIMessage(content="A summary for your doctor.")]
    out = _send(client, "what is this for?")
    assert out.body.endswith(replies.SHARE_CHOOSE) and out.attachment is None
    assert session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one().pending_action == "share"


def test_stop_cancels_a_pending_share(client: TestClient, session: Session) -> None:
    _send(client, "SHARE")
    _send(client, "STOP")
    assert session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one().pending_action is None


def test_agent_share_tool_only_asks(client: TestClient, fake_llm: FakeChatModel, pdf_html: list[str]) -> None:
    fake_llm.agent_responses = [
        AIMessage(content="", tool_calls=[{"name": "manage_sharing", "args": {}, "id": "t1"}]),
        AIMessage(content="Sure."),
    ]
    out = _send(client, "I want my doctor to see my medicines")
    assert out.body == f"Sure.\n\n{replies.SHARE_CHOOSE}" and pdf_html == []


# ---------------------------------------------------------------- dashboard


def _alert(session: Session, mother_id: int, level: AlertLevel, reason: str) -> Alert:
    alert = Alert(mother_id=mother_id, level=level, reason=reason)
    session.add(alert)
    session.commit()
    return alert


def test_dashboard_lists_red_flags_first(client: TestClient, session: Session, lakshmi: Mother) -> None:
    assert lakshmi.id is not None
    _alert(session, lakshmi.id, AlertLevel.monitor, "monitor-reason")
    _alert(session, lakshmi.id, AlertLevel.emergency, "emergency-reason")
    _alert(session, lakshmi.id, AlertLevel.unclear, "unclear-reason")
    _alert(session, lakshmi.id, AlertLevel.urgent, "urgent-reason")
    html = client.get("/dashboard").text
    order = [html.index(f"{lvl}-reason") for lvl in ("emergency", "urgent", "unclear", "monitor")]
    assert order == sorted(order)


def test_acknowledge_and_resolve(client: TestClient, session: Session, lakshmi: Mother) -> None:
    alert = _alert(session, lakshmi.id or 0, AlertLevel.urgent, "urgent-reason")
    client.post(f"/dashboard/alerts/{alert.id}/acknowledge", data={"next_page": "/dashboard"})
    session.refresh(alert)
    assert alert.status == AlertStatus.acknowledged
    response = client.post(f"/dashboard/alerts/{alert.id}/resolve", data={"next_page": "https://evil.example"},
                           follow_redirects=False)  # fmt: skip
    assert response.headers["location"] == "/dashboard"
    session.refresh(alert)
    assert alert.status == AlertStatus.resolved and alert.resolved_at is not None
    assert alert.resolution is None  # no outcome given (or not one of ours)
    html = client.get("/dashboard").text
    attention = html.split('id="attention"', 1)[1].split('id="resolved"', 1)[0]
    assert "urgent-reason" not in attention  # gone from "needs attention"...
    assert "urgent-reason" in html.split('id="resolved"', 1)[1]  # ...and listed as resolved
    assert client.post(f"/dashboard/alerts/{alert.id}/delete").status_code == 404


def test_resolve_records_the_outcome(client: TestClient, session: Session, lakshmi: Mother) -> None:
    from app.web.dashboard import RESOLUTIONS

    alert = _alert(session, lakshmi.id or 0, AlertLevel.monitor, "low-mood-reason")
    client.post(f"/dashboard/alerts/{alert.id}/resolve", data={"resolution": RESOLUTIONS[0]})
    session.refresh(alert)
    assert alert.resolution == RESOLUTIONS[0]
    assert RESOLUTIONS[0] in client.get(f"/dashboard/mothers/{lakshmi.id}").text
    entry = session.exec(select(AuditLog).where(AuditLog.action == "alert.resolved")).one()
    assert entry.detail["resolution"] == RESOLUTIONS[0]


def test_health_worker_messages_her_about_an_alert(client: TestClient, session: Session, lakshmi: Mother) -> None:
    alert = _alert(session, lakshmi.id or 0, AlertLevel.urgent, "fever-reason")
    page = client.get("/dashboard").text
    assert "Message her" in page and replies.health_worker_hello("Lakshmi") in page  # prefilled, editable

    r = client.post(f"/dashboard/alerts/{alert.id}/message",
                    data={"text": "Hello Lakshmi, I will call you now.", "sender": " S. Kavya,  ASHA ",
                          "next_page": "/dashboard#attention-section"}, follow_redirects=False)  # fmt: skip
    assert r.headers["location"] == "/dashboard?contact=sent#attention-section"

    sent = session.exec(select(Message).where(Message.kind == "health_worker")).one()
    assert sent.direction == Direction.outbound and sent.phone == lakshmi.phone
    assert sent.body == "Hello Lakshmi, I will call you now.\n\n– S. Kavya, ASHA"
    assert not sent.service_initiated  # a person's message: not counted in the daily limit
    session.refresh(alert)
    assert alert.status == AlertStatus.acknowledged and alert.contacted_by == "S. Kavya, ASHA"
    entry = session.exec(select(AuditLog).where(AuditLog.action == "alert.contacted")).one()
    assert entry.detail["result"] == "sent" and "call you now" not in str(entry.detail)  # never the text
    assert "messaged" in client.get("/dashboard").text
    assert "Your health worker" in client.get("/simulator/thread", params={"phone": LAKSHMI_PHONE}).text


def test_health_worker_message_needs_text_and_the_whatsapp_window(
    client: TestClient, session: Session, lakshmi: Mother
) -> None:
    alert = _alert(session, lakshmi.id or 0, AlertLevel.urgent, "fever-reason")
    empty = client.post(f"/dashboard/alerts/{alert.id}/message", data={"text": "  "}, follow_redirects=False)
    assert empty.headers["location"] == "/dashboard?contact=empty"

    lakshmi.channel = "whatsapp"  # and she has not written in the last 24 hours
    session.add(lakshmi)
    session.commit()
    r = client.post(f"/dashboard/alerts/{alert.id}/message", data={"text": "Hello"}, follow_redirects=False)
    assert r.headers["location"] == "/dashboard?contact=outside_window"
    assert "within 24 hours" in client.get(r.headers["location"]).text
    session.refresh(alert)
    assert alert.status == AlertStatus.open and alert.contacted_at is None
    assert session.exec(select(Message).where(Message.kind == "health_worker")).first() is None
    assert client.post("/dashboard/alerts/999/message", data={"text": "Hi"}).status_code == 404


def test_coming_in_v2_items_are_disabled(client: TestClient) -> None:
    html = client.get("/dashboard").text
    for item in ("Family support circle (tells her family how to help)", "Baby danger signs", "ABHA integration", "Offline mode for ASHAs"):
        button = re.search(rf"<button[^>]*>{re.escape(item)}</button>", html)
        assert button and "disabled" in button.group(0), item


def test_mother_page_and_full_report(client: TestClient, session: Session, lakshmi: Mother) -> None:
    assert "Nothing sent to her yet" in client.get(f"/dashboard/mothers/{lakshmi.id}").text

    report = client.post(f"/dashboard/mothers/{lakshmi.id}/report")
    assert report.status_code == 200 and report.content.startswith(b"%PDF")
    audit = session.exec(select(AuditLog).where(AuditLog.action == "report.generated")).one()
    assert audit.actor == "health_worker"

    page = client.get(f"/dashboard/mothers/{lakshmi.id}").text
    assert f"/reports/{audit.detail['file']}" in page
    assert client.get("/dashboard/mothers/999").status_code == 404


def test_her_report_shows_on_her_page(client: TestClient, session: Session, lakshmi: Mother) -> None:
    page = client.get(f"/dashboard/mothers/{lakshmi.id}").text
    assert f"/dashboard/mothers/{lakshmi.id}/report/view" in page  # embedded, live
    view = client.get(f"/dashboard/mothers/{lakshmi.id}/report/view")
    assert view.status_code == 200 and MARKERS["medications"] in view.text
    assert view.headers["cache-control"] == "no-store"
    entry = session.exec(select(AuditLog).where(AuditLog.action == "report.viewed")).one()
    assert entry.actor == "health_worker" and entry.detail == {}
    assert client.get("/dashboard/mothers/999/report/view").status_code == 404
