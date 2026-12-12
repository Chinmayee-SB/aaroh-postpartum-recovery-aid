"""The six commands, handled in code (never by the model). A command ends the turn.

Status rules:
- PAUSE:  active -> paused
- RESUME: paused -> active only. It does not undo STOP.
- STOP:   any -> stopped. Only a fresh consent (Phase 6 onboarding) restarts.
- REPORT: her one-page PDF (every category: it is her own copy).
- SHARE:  asks which parts her doctor may see, then sends a PDF with only those
          (app/reports/sharing.py).
Every command is written to audit_log.
"""

import logging
from enum import StrEnum
from pathlib import Path

from sqlmodel import Session, col, select

from app.agent import replies
from app.audit import audit
from app.models import CarePlan, Mother, MotherStatus, PlanStatus, utcnow
from app.reports import sharing
from app.safety.redflags import keywordbook

log = logging.getLogger(__name__)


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


def _has_verified_plan(session: Session, mother_id: int) -> bool:
    return session.exec(
        select(col(CarePlan.id)).where(CarePlan.mother_id == mother_id, CarePlan.status == PlanStatus.verified)
    ).first() is not None


def not_ready(session: Session, mother: Mother, status: MotherStatus) -> str | None:
    """Why REPORT / SHARE cannot run yet, or None."""
    if status == MotherStatus.stopped:
        return replies.IS_STOPPED
    if status == MotherStatus.pending:
        return replies.NOT_STARTED
    if not _has_verified_plan(session, mother.id or 0):
        return replies.REPORT_NO_PLAN
    return None


def _report(session: Session, mother_id: int) -> replies.Reply:
    from app.reports.report import CATEGORIES, write_report  # local: loads WeasyPrint

    try:
        path = write_report(session, mother_id, list(CATEGORIES), actor="mother", purpose="her own copy")
    except Exception:
        log.exception("REPORT: could not build the PDF")
        return replies.Reply(replies.REPORT_FAILED)
    return replies.Reply(replies.REPORT_READY, path)


def handle_command(session: Session, mother: Mother, command: Command) -> replies.Reply:
    """Apply the command to her state, audit it, and return the reply (and any PDF).

    Adds changes to the session; the caller commits.
    """
    before = MotherStatus(mother.status)
    reply: str
    document: Path | None = None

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
            mother.checkin_pending_at = mother.pending_action = None
            reply = replies.STOPPED
        case Command.REPORT:
            blocked = not_ready(session, mother, before)
            if blocked:
                reply = blocked
            else:
                made = _report(session, mother.id or 0)
                reply, document = made.text, made.document
        case Command.SHARE:
            reply = not_ready(session, mother, before) or sharing.start_share(session, mother)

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
    return replies.Reply(reply, document)
