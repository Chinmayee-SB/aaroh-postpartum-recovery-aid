"""/webhooks/whatsapp: WhatsApp messages from Meta's WhatsApp Cloud API.

GET  Meta's one-time check when you save the Callback URL: echo hub.challenge if
     hub.verify_token equals META_WA_VERIFY_TOKEN.
POST 1. Check X-Hub-Signature-256 (App Secret). Unsigned or forged requests get 403.
     2. Answer 200 at once; handle each new message in the background.
        Delivery/read receipts ("statuses") are ignored. Retried ids are skipped.

In the Meta app: WhatsApp -> Configuration -> Callback URL <tunnel URL>/webhooks/whatsapp,
then subscribe to the "messages" webhook field.
"""

import json
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import PlainTextResponse, Response

from app.agent import replies
from app.agent.graph import handle_incoming
from app.channels.base import IncomingMessage, OutgoingMessage, already_handled, record_unreadable
from app.channels.whatsapp import download_media, get_whatsapp_channel, signature_is_valid, verify_token_matches

router = APIRouter(tags=["whatsapp"])
log = logging.getLogger(__name__)

PATH = "/webhooks/whatsapp"


@router.get(PATH)
def verify(request: Request) -> Response:
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and verify_token_matches(q.get("hub.verify_token")):
        return PlainTextResponse(q.get("hub.challenge", ""))
    log.warning("whatsapp: webhook verification refused (wrong verify token?)")
    return Response("Verification failed", status_code=403)


def messages_in(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """The incoming messages in a webhook payload (receipts and other events dropped)."""
    found = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            if change.get("field") == "messages":
                found += change.get("value", {}).get("messages", [])
    return found


def statuses_in(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Delivery receipts (sent / delivered / read / failed) for messages we sent."""
    found = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            if change.get("field") == "messages":
                found += change.get("value", {}).get("statuses", [])
    return found


def _text_of(message: dict[str, Any]) -> str | None:
    kind = message.get("type")
    if kind == "text":
        return (message.get("text", {}).get("body") or "").strip() or None
    if kind == "button":  # quick-reply button on a template
        return message.get("button", {}).get("text")
    if kind == "interactive":
        reply = message.get("interactive", {})
        return (reply.get("button_reply") or reply.get("list_reply") or {}).get("title")
    return None


def _process(message: dict[str, Any]) -> None:
    phone = "+" + str(message.get("from", "")).lstrip("+")
    wamid = message.get("id")
    text = _text_of(message)
    media_path = media_type = None
    if message.get("type") == "audio":
        audio = message.get("audio", {})
        media_type = str(audio.get("mime_type", "audio/ogg")).split(";")[0].strip()
        try:
            media_path = download_media(str(audio["id"]), media_type)
        except Exception as exc:
            log.warning("whatsapp: voice note download failed: %s: %s", type(exc).__name__, str(exc)[:200])
            media_type = None
    elif text is None:  # photo, document, sticker, location...: we cannot read it
        record_unreadable(phone, "whatsapp", wamid, message.get("type"))
        get_whatsapp_channel().send(OutgoingMessage(phone=phone, text=replies.MEDIA_NOT_SUPPORTED))
        return
    if text is None and media_path is None:
        record_unreadable(phone, "whatsapp", wamid, "audio")
        get_whatsapp_channel().send(OutgoingMessage(phone=phone, text=replies.VOICE_FAILED))
        return
    handle_incoming(IncomingMessage(channel="whatsapp", phone=phone, text=text, media_path=media_path,
                                    media_type=media_type, external_id=wamid))  # fmt: skip


def _process_safely(message: dict[str, Any]) -> None:
    """A background failure (e.g. an expired token) is logged, never raised."""
    try:
        _process(message)
    except Exception as exc:
        log.error("whatsapp: could not handle message: %s: %s", type(exc).__name__, str(exc)[:300])


@router.post(PATH)
async def whatsapp_webhook(request: Request, background_tasks: BackgroundTasks) -> Response:
    body = await request.body()
    if not signature_is_valid(body, request.headers.get("x-hub-signature-256")):
        log.warning("whatsapp: rejected a webhook with a bad or missing signature")
        return Response("Invalid signature", status_code=403)
    try:
        payload = json.loads(body)
    except ValueError:
        return Response("Bad JSON", status_code=400)
    for status in statuses_in(payload):  # delivery receipts: only failures matter
        if status.get("status") == "failed":
            errors = [f"{e.get('code')} {e.get('title', '')}: {e.get('error_data', {}).get('details', '')}"[:200]
                      for e in status.get("errors", [])]  # fmt: skip
            log.error("whatsapp: message %s NOT delivered: %s", str(status.get("id"))[-12:], "; ".join(errors))
    seen: set[str] = set()
    for message in messages_in(payload):
        wamid = message.get("id")
        if wamid in seen or already_handled(wamid):
            continue
        seen.add(wamid)
        background_tasks.add_task(_process_safely, message)
    return Response(status_code=200)
