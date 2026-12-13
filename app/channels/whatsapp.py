"""WhatsApp through Meta's WhatsApp Cloud API.

Inbound:  POST /webhooks/whatsapp (app/web/whatsapp_webhook.py) checks
          X-Hub-Signature-256 (App Secret), answers 200 at once and handles the
          message in the background.
Outbound: `WhatsAppChannel.send()` posts to the Graph API (never the webhook response).

The test number from "API Setup" is free and can message up to 5 verified numbers.
WhatsApp's 24-hour rule: free-form text only within 24 hours of her last message.
Outside it `send` raises OutsideWindowError (the scheduler records the reminder as
held). Never log the token or the App Secret.
"""

import hashlib
import hmac
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

from app.channels.base import Channel, OutgoingMessage, OutsideWindowError, in_whatsapp_window, record_outgoing
from app.config import get_settings
from app.retry import with_retry

log = logging.getLogger(__name__)

MAX_BODY = 4096  # WhatsApp text limit
MAX_CAPTION = 1024  # WhatsApp document caption limit
REPORT_FILENAME = "Aaroh-report.pdf"
MAX_MEDIA_BYTES = 16 * 1024 * 1024
_AUDIO_SUFFIX = {"audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/amr": ".amr",
                 "audio/aac": ".aac", "audio/webm": ".webm"}  # fmt: skip


class WhatsAppNotConfigured(RuntimeError):
    pass


class WhatsAppAPIError(RuntimeError):
    """Graph API refused the call. The message carries Meta's code and text, never the token."""


class _Retryable(Exception):
    pass


def _secret(value: object) -> str:
    return value.get_secret_value().strip() if value is not None else ""  # type: ignore[attr-defined]


def _graph(path: str) -> str:
    return f"https://graph.facebook.com/{get_settings().meta_graph_version}/{path}"


def _headers() -> dict[str, str]:
    token = _secret(get_settings().meta_wa_token)
    if not token:
        raise WhatsAppNotConfigured("META_WA_TOKEN is missing in .env")
    return {"Authorization": f"Bearer {token}"}


def _check(response: httpx.Response, what: str) -> dict[str, Any]:
    if response.status_code == 429 or response.status_code >= 500:
        raise _Retryable(f"{what}: HTTP {response.status_code}")
    try:
        data: dict[str, Any] = response.json()
    except ValueError:
        data = {}
    if response.status_code >= 400:
        err = data.get("error", {})
        hint = " (the access token may have expired: generate a new one)" if err.get("code") == 190 else ""
        raise WhatsAppAPIError(f"{what}: HTTP {response.status_code}, code {err.get('code')}: "
                               f"{str(err.get('message', ''))[:200]}{hint}")  # fmt: skip
    return data


def split_body(text: str, limit: int = MAX_BODY) -> list[str]:
    """Split a long message at line breaks, then hard boundaries."""
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    current = ""
    for line in text.split("\n"):
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            parts.append(current)
        while len(line) > limit:
            parts.append(line[:limit])
            line = line[limit:]
        current = line
    if current:
        parts.append(current)
    return parts


class WhatsAppChannel(Channel):
    name = "whatsapp"

    def _post(self, payload: dict[str, Any]) -> str:
        """Send one message; returns Meta's message id (wamid...)."""
        number_id = (get_settings().meta_wa_phone_number_id or "").strip()
        if not number_id:
            raise WhatsAppNotConfigured("META_WA_PHONE_NUMBER_ID is missing in .env")

        def call() -> str:
            try:
                r = httpx.post(_graph(f"{number_id}/messages"), json=payload, headers=_headers(), timeout=20)
            except httpx.TransportError as exc:
                raise _Retryable(type(exc).__name__) from exc
            return str(_check(r, "WhatsApp send")["messages"][0]["id"])

        return with_retry(call, what="WhatsApp send", retry_on=(_Retryable,))

    def _upload(self, path: Path, mime: str = "application/pdf") -> str:
        """Upload a PDF or voice note to WhatsApp's media store; returns its media id."""
        number_id = (get_settings().meta_wa_phone_number_id or "").strip()
        if not number_id:
            raise WhatsAppNotConfigured("META_WA_PHONE_NUMBER_ID is missing in .env")

        def call() -> str:
            try:
                r = httpx.post(_graph(f"{number_id}/media"), headers=_headers(), timeout=30,
                               data={"messaging_product": "whatsapp", "type": mime},
                               files={"file": (path.name, path.read_bytes(), mime)})  # fmt: skip
            except httpx.TransportError as exc:
                raise _Retryable(type(exc).__name__) from exc
            return str(_check(r, "WhatsApp media upload")["id"])

        return with_retry(call, what="WhatsApp media upload", retry_on=(_Retryable,))

    def send(self, msg: OutgoingMessage) -> None:
        if not in_whatsapp_window(msg.phone):
            raise OutsideWindowError(f"No message from {msg.phone[:-4]}XXXX in the last 24 hours")
        to = msg.phone.removeprefix("+")
        base = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to}
        if msg.document is not None:  # the report: one document with the text as its caption
            media_id = self._upload(msg.document)
            ids = [self._post({**base, "type": "document", "document": {
                "id": media_id, "filename": REPORT_FILENAME, "caption": msg.text[:MAX_CAPTION]}})]  # fmt: skip
        elif msg.audio is not None:  # a voice note: WhatsApp allows no caption on audio
            ids = [self._post({**base, "type": "audio", "audio": {"id": self._upload(msg.audio, "audio/ogg")}})]
        else:
            ids = [self._post({**base, "type": "text", "text": {"body": part, "preview_url": False}})
                   for part in split_body(msg.text)]  # fmt: skip
        record_outgoing(msg, channel=self.name, external_id=",".join(ids))
        log.info("whatsapp: sent %s (%d part(s))", msg.kind.value, len(ids))


@lru_cache
def get_whatsapp_channel() -> WhatsAppChannel:
    return WhatsAppChannel()


# ---------------------------------------------------------------- inbound helpers


def signature_is_valid(body: bytes, header: str | None) -> bool:
    """Meta signs each webhook body with the App Secret: 'sha256=<hex HMAC>'."""
    secret = _secret(get_settings().meta_app_secret)
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def verify_token_matches(token: str | None) -> bool:
    expected = _secret(get_settings().meta_wa_verify_token)
    return bool(expected) and token is not None and hmac.compare_digest(expected, token)


def download_media(media_id: str, mime_type: str) -> Path:
    """Voice note: ask the Graph API for its URL, then fetch it (both with the token)."""
    s = get_settings()
    s.uploads_dir.mkdir(parents=True, exist_ok=True)
    path = s.uploads_dir / f"{uuid4().hex}{_AUDIO_SUFFIX.get(mime_type.split(';')[0].strip(), '.bin')}"

    def fetch() -> Path:
        size = 0
        try:
            info = _check(httpx.get(_graph(media_id), headers=_headers(), timeout=20), "WhatsApp media lookup")
            with httpx.stream("GET", info["url"], headers=_headers(), follow_redirects=True, timeout=30) as r:
                if r.status_code >= 400:
                    r.read()
                    _check(r, "WhatsApp media download")
                with path.open("wb") as out:
                    for chunk in r.iter_bytes():
                        size += len(chunk)
                        if size > MAX_MEDIA_BYTES:
                            raise ValueError("voice note is larger than 16 MB")
                        out.write(chunk)
        except httpx.TransportError as exc:
            path.unlink(missing_ok=True)
            raise _Retryable(type(exc).__name__) from exc
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return path

    return with_retry(fetch, what="WhatsApp media download", retry_on=(_Retryable,))
