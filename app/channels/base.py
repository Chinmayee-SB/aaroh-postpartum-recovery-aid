"""Channel-agnostic message types and the Channel interface.

The core only ever sees IncomingMessage and OutgoingMessage. Inbound endpoints
(Twilio webhook, simulator form) acknowledge at once and run `handle_incoming`
as a background task; replies always leave through `Channel.send()`, never as
the HTTP response. (Twilio gives a webhook only 15 seconds.)
"""

from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, Field
from sqlmodel import Session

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
            service_initiated=msg.service_initiated,
            external_id=external_id,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return row
