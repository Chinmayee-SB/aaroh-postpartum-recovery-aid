"""Conversation entry point.

Phase 1: a plain function. Save the message -> commands -> otherwise a short
"noted" reply. Phase 2 replaces the fallback with the LangGraph conversation
graph (normalise -> commands -> extract -> safety -> agent -> policy -> send).

Runs as a background task: inbound endpoints acknowledge first, then call this.
"""

from sqlmodel import Session, select

from app.agent import replies
from app.agent.commands import handle_command, parse_command
from app.channels import get_channel
from app.channels.base import IncomingMessage, OutgoingMessage
from app.db import get_engine
from app.models import Direction, Message, MessageKind, Mother


def handle_incoming(msg: IncomingMessage) -> None:
    channel = get_channel(msg.channel)
    try:
        with Session(get_engine()) as session:
            mother = session.exec(select(Mother).where(Mother.phone == msg.phone)).first()
            mother_id = mother.id if mother else None

            session.add(
                Message(
                    mother_id=mother_id,
                    phone=msg.phone,
                    direction=Direction.inbound,
                    channel=msg.channel,
                    kind=MessageKind.inbound,
                    body=msg.text or "",
                    media_type=msg.media_type,
                    external_id=msg.external_id,
                    created_at=msg.received_at,
                )
            )
            if mother:
                mother.last_inbound_at = msg.received_at
                session.add(mother)
            session.commit()

            text, kind = _route(session, mother, msg)
            session.commit()
    finally:
        # Never keep audio: delete it whether or not handling succeeded.
        if msg.media_path is not None:
            msg.media_path.unlink(missing_ok=True)

    channel.send(OutgoingMessage(phone=msg.phone, mother_id=mother_id, text=text, kind=kind))


def _route(session: Session, mother: Mother | None, msg: IncomingMessage) -> tuple[str, MessageKind]:
    if mother is None:
        # Onboarding for new numbers arrives in Phase 6.
        return replies.NOT_REGISTERED, MessageKind.system

    if msg.media_path is not None:
        # Kannada speech-to-text arrives in Phase 3.
        return replies.VOICE_NOT_YET, MessageKind.reply

    command = parse_command(msg.text)
    if command is not None:
        return handle_command(session, mother, command), MessageKind.command

    return replies.NOTED, MessageKind.reply
