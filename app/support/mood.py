"""Support when she says she feels low. Everything she gets is fixed, approved content;
nothing here is written by the model.

When a rule marked `support: mood` fires (app/safety/rules.yaml), `start()`:
1. offers a call: "send 1 and a health worker will call you" (once; never nags);
2. sends a short Kannada calm voice note (at most once a day);
3. starts one small step a day for the next SUPPORT_DAYS days (sent by the scheduler,
   inside the daily message limit).
Her "1" is read by code (`handle_call_answer`) and puts "Call requested" on the dashboard.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlmodel import Session, col, select

from app.agent import replies
from app.audit import audit
from app.config import get_settings
from app.models import Alert, AlertLevel, AlertStatus, Message, Mother

SUPPORT_DAYS = 5  # small steps on the days after she said she feels low
SUPPORT_TIME = time(11, 0)  # mid-morning: after the morning reminder, before the check-in
CALM_VOICE = Path(__file__).resolve().parent / "calm_kn.ogg"  # sent on WhatsApp (Opus voice note)
CALM_VOICE_WEB = CALM_VOICE.with_suffix(".m4a")  # same voice, for the simulator (Safari cannot play OGG)
CALL_RULE = "CALL-REQUEST"
YES = {"1", "೧", "yes", "y", "ok", "haudu", "houdu", "sari", "call", "call me", "ಹೌದು", "ಸರಿ"}
_STRIP = " \t\r\n.!?,;:\"'"


@dataclass
class MoodSupport:
    lines: list[str] = field(default_factory=list)  # added under her reply
    audio: Path | None = None  # the calm voice note, sent after the reply


def _today() -> date:
    return datetime.now(ZoneInfo(get_settings().timezone)).date()


def _voice_sent_today(session: Session, mother_id: int, today: date) -> bool:
    start = datetime.combine(today, time(0), ZoneInfo(get_settings().timezone))
    return session.exec(
        select(col(Message.id)).where(Message.mother_id == mother_id, Message.attachment == CALM_VOICE.name,
                                      Message.created_at >= start)
    ).first() is not None  # fmt: skip


def call_requested(session: Session, mother_id: int) -> bool:
    """She already asked for a call and no one has closed it yet."""
    return session.exec(
        select(col(Alert.id)).where(Alert.mother_id == mother_id, Alert.rule_id == CALL_RULE,
                                    Alert.status != AlertStatus.resolved)
    ).first() is not None  # fmt: skip


def start(session: Session, mother: Mother, today: date | None = None) -> MoodSupport:
    """Call offer, voice note and small steps. Caller commits."""
    assert mother.id is not None
    today = today or _today()
    support = MoodSupport()
    if CALM_VOICE.exists() and not _voice_sent_today(session, mother.id, today):
        support.audio = CALM_VOICE
        support.lines.append(replies.CALM_VOICE_INTRO)
    if mother.pending_action is None and not call_requested(session, mother.id):
        mother.pending_action = "call_offer"
        support.lines.append(replies.CALL_OFFER)
    if mother.support_from is None or (today - mother.support_from).days > SUPPORT_DAYS:
        mother.support_from = today
    session.add(mother)
    audit(session, actor="system", action="support.started", mother_id=mother.id,
          detail={"voice_note": support.audio is not None, "call_offered": replies.CALL_OFFER in support.lines,
                  "small_steps_from": mother.support_from.isoformat()})  # fmt: skip
    return support


def handle_call_answer(session: Session, mother: Mother, text: str | None) -> replies.Reply | None:
    """Her answer to the call offer. "1" -> a call request on the dashboard. Anything
    else: the offer lapses quietly and her message is handled as usual. Caller commits."""
    assert mother.id is not None
    mother.pending_action = None
    session.add(mother)
    if (text or "").strip(_STRIP).lower() not in YES:
        return None
    from app.safety.actions import flag_for_health_worker  # local: actions imports this module

    flag_for_health_worker(session, mother_id=mother.id, level=AlertLevel.urgent, rule_id=CALL_RULE,
                           reason="Call requested: she is feeling low and asked a health worker to call her.")  # fmt: skip
    return replies.Reply(replies.CALL_REQUESTED)


def tip_for(support_from: date | None, today: date) -> str | None:
    """Today's small step, or None outside the SUPPORT_DAYS days after `support_from`."""
    if support_from is None:
        return None
    day = (today - support_from).days
    if not 1 <= day <= min(SUPPORT_DAYS, len(replies.SUPPORT_TIPS)):
        return None
    return replies.support_tip(*replies.SUPPORT_TIPS[day - 1])
