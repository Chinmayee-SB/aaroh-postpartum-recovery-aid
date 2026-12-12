"""WhatsApp (Meta Cloud API): sending, the webhook, voice notes. The Graph API is
faked (the `whatsapp` fixture and `download_media`); signatures use the real HMAC."""

import hashlib
import hmac
import json
import shutil
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlmodel import Session, select

from app.agent import replies
from app.channels.base import OutgoingMessage, OutsideWindowError
from app.channels.whatsapp import WhatsAppChannel, split_body
from app.models import Direction, Message, MessageKind, Mother, utcnow
from data.synthetic.seed import LAKSHMI_PHONE
from tests.conftest import KANNADA_CLIP, WA_APP_SECRET, WA_VERIFY_WORD, FakeChatModel



def _payload(*messages: dict[str, Any], statuses: bool = False) -> bytes:
    value: dict[str, Any] = {"messaging_product": "whatsapp", "metadata": {"phone_number_id": "123"}}
    if messages:
        value["messages"] = list(messages)
    if statuses:
        value["statuses"] = [{"id": "wamid.out", "status": "delivered"}]
    return json.dumps({"object": "whatsapp_business_account",
                       "entry": [{"id": "1", "changes": [{"field": "messages", "value": value}]}]}).encode()  # fmt: skip


def _text(body: str, wamid: str = "wamid.in1", phone: str = LAKSHMI_PHONE) -> dict[str, Any]:
    return {"from": phone.lstrip("+"), "id": wamid, "timestamp": "1", "type": "text", "text": {"body": body}}


def _post(client: TestClient, body: bytes, secret: str = WA_APP_SECRET) -> int:
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/webhooks/whatsapp", content=body,
                       headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"}).status_code  # fmt: skip


def test_webhook_verification(client: TestClient, whatsapp: list[dict[str, Any]]) -> None:
    ok = client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": WA_VERIFY_WORD,
                                              "hub.challenge": "12345"})  # fmt: skip
    assert (ok.status_code, ok.text) == (200, "12345")
    bad = client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "nope",
                                               "hub.challenge": "12345"})  # fmt: skip
    assert bad.status_code == 403


def test_webhook_rejects_a_bad_signature(client: TestClient, session: Session, whatsapp: list[dict[str, Any]]) -> None:
    body = _payload(_text("HELP"))
    assert _post(client, body, secret="wrong") == 403
    assert client.post("/webhooks/whatsapp", content=body).status_code == 403
    assert session.exec(select(Message)).all() == [] and whatsapp == []


def test_text_message_is_answered_out_of_band(
    client: TestClient, session: Session, whatsapp: list[dict[str, Any]]
) -> None:
    assert _post(client, _payload(_text("HELP"))) == 200
    (sent,) = whatsapp
    assert sent["to"] == LAKSHMI_PHONE.lstrip("+") and sent["text"]["body"] == replies.HELP
    lakshmi = session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).one()
    assert lakshmi.channel == "whatsapp"
    out = session.exec(select(Message).where(Message.direction == Direction.outbound)).one()
    assert out.external_id == "wamid.fake1"


def test_retries_and_receipts_are_ignored(client: TestClient, whatsapp: list[dict[str, Any]]) -> None:
    body = _payload(_text("HELP", wamid="wamid.same"))
    assert _post(client, body) == 200 and _post(client, body) == 200
    assert _post(client, _payload(statuses=True)) == 200
    assert len(whatsapp) == 1


def test_photo_gets_a_polite_reply(client: TestClient, whatsapp: list[dict[str, Any]], fake_llm: FakeChatModel) -> None:
    photo = {"from": LAKSHMI_PHONE.lstrip("+"), "id": "wamid.img", "type": "image", "image": {"id": "m1"}}
    _post(client, _payload(photo))
    assert whatsapp[0]["text"]["body"] == replies.MEDIA_NOT_SUPPORTED and fake_llm.extraction_calls == 0


def test_voice_note_is_transcribed_then_deleted(
    client: TestClient, session: Session, whatsapp: list[dict[str, Any]], fake_llm: FakeChatModel,
    fake_asr: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    downloaded = tmp_path / "uploads" / "note.ogg"

    def download(media_id: str, mime_type: str) -> Path:
        assert (media_id, mime_type) == ("media-9", "audio/ogg")
        downloaded.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(KANNADA_CLIP, downloaded)
        return downloaded

    monkeypatch.setattr("app.web.whatsapp_webhook.download_media", download)
    fake_asr.text = "ಕ್ಯಾಲ್ಸಿಯಂ ಮಾತ್ರೆ ಯಾವಾಗ?"
    fake_llm.agent_responses = [AIMessage(content="ಬೆಳಿಗ್ಗೆ 9.\n\n9 AM.")]
    voice = {"from": LAKSHMI_PHONE.lstrip("+"), "id": "wamid.voice", "type": "audio",
             "audio": {"id": "media-9", "mime_type": "audio/ogg; codecs=opus", "voice": True}}  # fmt: skip
    _post(client, _payload(voice))

    inbound = session.exec(select(Message).where(Message.direction == Direction.inbound)).one()
    assert inbound.body == fake_asr.text and inbound.media_type == "audio/ogg"
    assert not downloaded.exists()
    assert whatsapp[-1]["text"]["body"].endswith("9 AM.")


def test_send_needs_the_24_hour_window(engine: Any, session: Session, whatsapp: list[dict[str, Any]]) -> None:
    with pytest.raises(OutsideWindowError):
        WhatsAppChannel().send(OutgoingMessage(phone="+919999900001", text="hi", kind=MessageKind.reminder))
    session.add(Message(phone="+919999900001", direction=Direction.inbound, channel="whatsapp", body="hi",
                        created_at=utcnow() - timedelta(hours=1)))  # fmt: skip
    session.commit()
    WhatsAppChannel().send(OutgoingMessage(phone="+919999900001", text="hello"))
    assert whatsapp[0]["to"] == "919999900001" and whatsapp[0]["type"] == "text"


def test_long_messages_are_split() -> None:
    parts = split_body("a" * 3000 + "\n" + "b" * 3000)
    assert [len(p) for p in parts] == [3000, 3000]
