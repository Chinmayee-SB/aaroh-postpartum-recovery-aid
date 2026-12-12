"""The six commands, handled in code (never by the model). A command ends the turn.

Status rules:
- PAUSE:  active -> paused
- RESUME: paused -> active only. It does not undo STOP.
- STOP:   any -> stopped. Only a fresh consent (Phase 6 onboarding) restarts.
- REPORT, SHARE: "not available yet" until Phase 7.
Every command is written to audit_log.
"""

from enum import StrEnum

from sqlmodel import Session

from app.agent import replies
from app.audit import audit
from app.models import Mother, MotherStatus, utcnow
from app.safety.redflags import keywordbook


class Command(StrEnum):
    HELP = "HELP"
    PAUSE = "PAUSE"
    RESUME = "RESUME"
    STOP = "STOP"
    REPORT = "REPORT"
    SHARE = "SHARE"


# Kannada command words (ಸಹಾಯ, virama, ...) live in app/safety/keywords.yaml.
_STRIP_CHARS = " \t\r\n.!?,;:\"'"


def parse_command(text: str | None) -> Command | None:
    """Return the command if the whole message is one command word.

    Case-insensitive and whitespace-tolerant (" Pause ", "help!"). A command word
    inside a sentence ("help me with my tablets") is not a command; that goes to
    the agent.
    """
    if not text:
        return None
    word = text.strip(_STRIP_CHARS)
    try:
        return Command(word.upper())
    except ValueError:
        pass
    kannada = keywordbook().commands.get(word.lower())
    return Command(kannada) if kannada else None


def handle_command(session: Session, mother: Mother, command: Command) -> str:
    """Apply the command to her state, audit it, and return the reply text.

    Adds changes to the session; the caller commits.
    """
    before = MotherStatus(mother.status)
    reply: str

    match command:
        case Command.HELP:
            reply = replies.HELP
        case Command.PAUSE:
            if before == MotherStatus.active:
                mother.status = MotherStatus.paused
                reply = replies.PAUSED
            elif before == MotherStatus.paused:
                reply = replies.ALREADY_PAUSED
            elif before == MotherStatus.pending:
                reply = replies.NOT_STARTED
            else:
                reply = replies.IS_STOPPED
        case Command.RESUME:
            if before == MotherStatus.paused:
                mother.status = MotherStatus.active
                reply = replies.RESUMED
            elif before == MotherStatus.active:
                reply = replies.ALREADY_ACTIVE
            elif before == MotherStatus.pending:
                reply = replies.NOT_STARTED
            else:
                reply = replies.IS_STOPPED
        case Command.STOP:
            mother.status = MotherStatus.stopped
            mother.onboarding_step = None  # only a fresh consent restarts
            mother.checkin_pending_at = None
            reply = replies.STOPPED
        case Command.REPORT | Command.SHARE:
            reply = replies.NOT_AVAILABLE_YET

    if mother.status != before:
        mother.updated_at = utcnow()
        session.add(mother)

    audit(
        session,
        actor="mother",
        action=f"command.{command.value.lower()}",
        mother_id=mother.id,
        detail={"status_before": before.value, "status_after": MotherStatus(mother.status).value},
    )
    return reply
