"""End-to-end through the simulator endpoint: post -> background task -> saved reply.

TestClient runs background tasks before returning, so the reply is saved by
the time `post()` returns.
"""

from pathlib import Path

from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.agent import replies
from app.config import get_settings
from app.models import Direction, Message, MessageKind, Mother, MotherStatus
from data.synthetic.seed import LAKSHMI_PHONE
from tests.conftest import FakeChatModel


def _messages(session: Session) -> list[Message]:
    return list(session.exec(select(Message).order_by(col(Message.id))).all())


def test_help_lists_commands(client: TestClient, session: Session) -> None:
    r = client.post("/simulator/send", data={"phone": LAKSHMI_PHONE, "text": "  help "})
    assert r.status_code == 202

    inbound, outbound = _messages(session)
    assert inbound.direction == Direction.inbound and inbound.body == "help"
    assert outbound.direction == Direction.outbound
    assert outbound.kind == MessageKind.command
    assert outbound.channel == "simulator"
    for word in ("HELP", "PAUSE", "RESUME", "STOP", "REPORT", "SHARE"):
        assert word in outbound.body


def test_pause_resume_shows_on_status_badge(client: TestClient, session: Session) -> None:
    def badge() -> str:
        html = client.get("/simulator/thread", params={"phone": LAKSHMI_PHONE}).text
        return html.split('id="status-badge"', 1)[1]

    assert "active" in badge()

    client.post("/simulator/send", data={"phone": LAKSHMI_PHONE, "text": "PAUSE"})
    assert "paused" in badge()

    client.post("/simulator/send", data={"phone": LAKSHMI_PHONE, "text": "resume"})
    assert "active" in badge()

    mother = session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one()
    assert mother.status == MotherStatus.active
    assert mother.last_inbound_at is not None


def test_commands_never_reach_gemini(client: TestClient, session: Session, fake_llm) -> None:
    for word in ("HELP", "PAUSE", "RESUME", "STOP", "REPORT", "SHARE"):
        client.post("/simulator/send", data={"phone": LAKSHMI_PHONE, "text": word})
    assert fake_llm.extraction_calls == 0 and fake_llm.agent_inputs == []
    assert all(m.kind == MessageKind.command for m in _messages(session) if m.direction == Direction.outbound)


def test_unreadable_voice_note_gets_fixed_reply_and_audio_deleted(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    r = client.post(
        "/simulator/send",
        data={"phone": LAKSHMI_PHONE},
        files={"audio": ("note.ogg", b"OggS not really audio", "audio/ogg")},
    )
    assert r.status_code == 202

    inbound, outbound = _messages(session)
    assert inbound.media_type == "audio/ogg"
    assert outbound.body == replies.VOICE_FAILED
    assert fake_llm.extraction_calls == 0 and fake_llm.agent_inputs == []

    uploads: Path = get_settings().uploads_dir
    assert list(uploads.iterdir()) == []  # upload and WAV copy both deleted


def test_non_audio_upload_rejected(client: TestClient, session: Session) -> None:
    r = client.post(
        "/simulator/send",
        data={"phone": LAKSHMI_PHONE},
        files={"audio": ("notes.txt", b"hello", "text/plain")},
    )
    assert r.status_code == 415
    assert _messages(session) == []


def test_empty_message_rejected(client: TestClient) -> None:
    r = client.post("/simulator/send", data={"phone": LAKSHMI_PHONE, "text": "   "})
    assert r.status_code == 400


def test_unknown_number_gets_not_registered(client: TestClient, session: Session) -> None:
    client.post("/simulator/send", data={"phone": "+910000000099", "text": "HELP"})
    inbound, outbound = _messages(session)
    assert inbound.mother_id is None
    assert outbound.body == replies.NOT_REGISTERED


def test_simulator_page_renders(client: TestClient) -> None:
    r = client.get("/simulator")
    assert r.status_code == 200
    assert "Lakshmi" in r.text and 'id="status-badge"' in r.text
