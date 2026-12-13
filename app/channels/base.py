"""Channel-agnostic message types and the Channel interface.

The core only ever sees IncomingMessage and OutgoingMessage. Inbound endpoints
(WhatsApp webhook, simulator form) acknowledge at once and run `handle_incoming`
as a background task; replies always leave through `Channel.send()`, never as
the HTTP response. (Meta expects a webhook to answer within seconds.)
"""

from abc import ABC, abstractmethod
from datetime import datetime, timedelta
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from app.db import get_engine
from app.models import Direction, Message, MessageKind, utcnow


class IncomingMessage(BaseModel):
    channel: str  # "simulator" | "whatsapp"
    phone: str
    text: str | None = None
    media_path: Path | None = None  # local file; deleted after processing
    media_type: str | None = None  # e.g. "audio/ogg"
    external_id: str | None = None
    received_at: datetime = Field(default_factory=utcnow)


class OutgoingMessage(BaseModel):
    phone: str
    text: str
    mother_id: int | None = None
    kind: MessageKind = MessageKind.reply
    service_initiated: bool = False  # reminders/check-ins: count toward the daily limit
    document: Path | None = None  # a PDF to attach (the report); `text` is its caption
    audio: Path | None = None  # a voice note to send (the calm note); `text` is not sent with it


WHATSAPP_WINDOW = timedelta(hours=24)


class OutsideWindowError(RuntimeError):
    """WhatsApp allows free-form messages only within 24 hours of her last message."""


def last_inbound_at(phone: str) -> datetime | None:
    """Her last message to us, from any channel. Uses the Message table, so a message
    from a number that was not registered yet still opens the window."""
    with Session(get_engine()) as session:
        when = session.exec(
            select(Message.created_at)
            .where(Message.phone == phone, Message.direction == Direction.inbound)
            .order_by(col(Message.created_at).desc())
        ).first()
    if when is not None and when.tzinfo is None:
        from datetime import UTC

        when = when.replace(tzinfo=UTC)
    return when


def in_whatsapp_window(phone: str, now: datetime | None = None) -> bool:
    last = last_inbound_at(phone)
    return last is not None and (now or utcnow()) - last < WHATSAPP_WINDOW


class Channel(ABC):
    name: ClassVar[str]

    @abstractmethod
    def send(self, msg: OutgoingMessage) -> None:
        """Deliver a message out-of-band and record it in the Message table."""


def record_outgoing(msg: OutgoingMessage, channel: str, external_id: str | None = None) -> Message:
    """Save an outgoing message. Every adapter calls this from `send()`."""
    with Session(get_engine()) as session:
        row = Message(
            mother_id=msg.mother_id,
            phone=msg.phone,
            direction=Direction.outbound,
            channel=channel,
            kind=msg.kind,
            body=msg.text,
            media_type="application/pdf" if msg.document else "audio/ogg" if msg.audio else None,
            attachment=(msg.document or msg.audio).name if (msg.document or msg.audio) else None,
            service_initiated=msg.service_initiated,
            external_id=external_id,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return row


def already_handled(external_id: str | None) -> bool:
    """True if this inbound message id was saved before (providers retry webhooks)."""
    if not external_id:
        return False
    with Session(get_engine()) as session:
        return session.exec(
            select(Message.id).where(Message.external_id == external_id, Message.direction == Direction.inbound)
        ).first() is not None


def record_unreadable(phone: str, channel: str, external_id: str | None, media_type: str | None) -> None:
    """Save an inbound message we cannot read (photo, failed download): it still
    opens the 24-hour window, and its id stops a retry being handled twice."""
    from app.models import Mother

    with Session(get_engine()) as session:
        mother = session.exec(select(Mother).where(Mother.phone == phone)).first()
        session.add(Message(mother_id=mother.id if mother else None, phone=phone, direction=Direction.inbound,
                            channel=channel, kind=MessageKind.inbound, body="[media not read]",
                            media_type=media_type, external_id=external_id))  # fmt: skip
        session.commit()
