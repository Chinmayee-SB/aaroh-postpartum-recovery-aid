import pytest
from sqlmodel import Session, col, select

from app.agent import replies
from app.agent.commands import Command, handle_command, parse_command
from app.models import AuditLog, Mother, MotherStatus

# ---------------------------------------------------------------- parsing


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("help", Command.HELP),
        ("HELP", Command.HELP),
        (" Pause ", Command.PAUSE),
        ("\tresume\n", Command.RESUME),
        ("Stop.", Command.STOP),
        ("report!", Command.REPORT),
        ("ShArE", Command.SHARE),
    ],
)
def test_parse_command_words(text: str, expected: Command) -> None:
    assert parse_command(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "   ",
        "hello",
        "helpp",
        "help me with my tablets",  # command word inside a sentence goes to the agent
        "please stop the pain",
        "PAUSE RESUME",
    ],
)
def test_non_commands_are_not_parsed(text: str | None) -> None:
    assert parse_command(text) is None


# ---------------------------------------------------------------- status changes


def _apply(session: Session, mother: Mother, command: Command) -> str:
    reply = handle_command(session, mother, command)
    session.commit()
    session.refresh(mother)
    return reply.text


def test_pause_then_resume(session: Session, lakshmi: Mother) -> None:
    assert lakshmi.status == MotherStatus.active

    assert _apply(session, lakshmi, Command.PAUSE) == replies.PAUSED
    assert lakshmi.status == MotherStatus.paused

    assert _apply(session, lakshmi, Command.RESUME) == replies.RESUMED
    assert lakshmi.status == MotherStatus.active


def test_resume_when_not_paused_changes_nothing(session: Session, lakshmi: Mother) -> None:
    assert _apply(session, lakshmi, Command.RESUME) == replies.ALREADY_ACTIVE
    assert lakshmi.status == MotherStatus.active


def test_pause_twice(session: Session, lakshmi: Mother) -> None:
    _apply(session, lakshmi, Command.PAUSE)
    assert _apply(session, lakshmi, Command.PAUSE) == replies.ALREADY_PAUSED
    assert lakshmi.status == MotherStatus.paused


@pytest.mark.parametrize("start", [MotherStatus.active, MotherStatus.paused])
def test_stop_from_any_status(session: Session, lakshmi: Mother, start: MotherStatus) -> None:
    lakshmi.status = start
    session.add(lakshmi)
    session.commit()

    assert _apply(session, lakshmi, Command.STOP) == replies.STOPPED
    assert lakshmi.status == MotherStatus.stopped


@pytest.mark.parametrize("command", [Command.RESUME, Command.PAUSE])
def test_stop_is_not_undone_by_resume_or_pause(
    session: Session, lakshmi: Mother, command: Command
) -> None:
    _apply(session, lakshmi, Command.STOP)
    assert _apply(session, lakshmi, command) == replies.IS_STOPPED
    assert lakshmi.status == MotherStatus.stopped


@pytest.mark.parametrize("command", [Command.REPORT, Command.SHARE])
def test_report_and_share_refused_after_stop(session: Session, lakshmi: Mother, command: Command) -> None:
    _apply(session, lakshmi, Command.STOP)
    result = handle_command(session, lakshmi, command)
    assert (result.text, result.document) == (replies.IS_STOPPED, None)
    assert lakshmi.pending_action is None


def test_every_command_is_audited(session: Session, lakshmi: Mother) -> None:
    for command in Command:
        _apply(session, lakshmi, command)

    rows = session.exec(
        select(AuditLog).where(col(AuditLog.action).startswith("command.")).order_by(col(AuditLog.id))
    ).all()
    assert [r.action for r in rows] == [f"command.{c.value.lower()}" for c in Command]
    assert all(r.actor == "mother" and r.mother_id == lakshmi.id for r in rows)

    pause = next(r for r in rows if r.action == "command.pause")
    assert pause.detail == {"status_before": "active", "status_after": "paused"}


def test_replies_are_kannada_then_english() -> None:
    kn, en = replies.HELP.split("\n\n", 1)
    assert any("ಀ" <= ch <= "೿" for ch in kn)  # Kannada Unicode block
    assert "You can send these words" in en
