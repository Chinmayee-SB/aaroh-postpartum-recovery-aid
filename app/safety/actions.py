"""What happens after the rules decide: alerts, messages to her chosen contacts,
and the fixed reply to her.

- EMERGENCY / URGENT: an alert per rule that fired, a message to each contact she
  chose (from her active consent, nobody else), and a fixed reply to her.
- Baby symptoms: fixed "contact your clinic or ASHA" reply and a health-worker flag.
- UNCLEAR: an open alert for the health worker and one clarifying question.
- MONITOR / nothing: no reply here; the agent answers.

A safety reply to her always goes out, even if she paused messages.
Alerts are committed before any message is sent (SQLite allows one writer).
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlmodel import Session, col, select

from app.agent import replies
from app.audit import audit
from app.channels import get_channel
from app.channels.base import OutgoingMessage
from app.config import get_settings
from app.db import get_engine
from app.models import (
    Alert,
    AlertLevel,
    Consent,
    MessageKind,
    Mother,
    Observation,
    Subject,
    utcnow,
)
from app.safety.redflags import NOTIFY_LEVELS, Assessment, Finding, label, rulebook
from app.support import mood

log = logging.getLogger(__name__)


@dataclass
class SafetyOutcome:
    reply: str | None = None  # fixed reply to her; None = let the agent answer
    alert_ids: list[int] = field(default_factory=list)
    notified: list[str] = field(default_factory=list)
    pending_ask: str | None = None  # clarifying topic we are waiting on
    suffix: str | None = None  # fixed lines added under the agent's answer (e.g. a helpline)
    audio: Path | None = None  # the calm voice note, sent after the reply (low mood)


def chosen_contacts(session: Session, mother_id: int) -> list[dict[str, Any]]:
    """The only people alerts go to: contacts in her latest, unrevoked consent."""
    consent = session.exec(
        select(Consent)
        .where(Consent.mother_id == mother_id, col(Consent.revoked_at).is_(None))
        .order_by(col(Consent.given_at).desc())
    ).first()
    return [c for c in (consent.emergency_contacts if consent else []) if c.get("phone")]


def flag_for_health_worker(
    session: Session, *, mother_id: int, reason: str, level: AlertLevel, rule_id: str,
    observation_id: int | None = None, actor: str = "system",
) -> Alert:  # fmt: skip
    """An open alert for the health-worker dashboard. Messages no one. Caller commits."""
    alert = Alert(mother_id=mother_id, observation_id=observation_id, level=level,
                  rule_id=rule_id, reason=reason[:500])  # fmt: skip
    session.add(alert)
    session.flush()
    audit(session, actor=actor, action="safety.flag", mother_id=mother_id,
          detail={"alert_id": alert.id, "rule_id": rule_id, "level": level.value})  # fmt: skip
    return alert


def _keyword_observation(session: Session, mother_id: int, message_id: int | None, f: Finding) -> int:
    """Keyword-only finding: put it on her timeline too, marked as unconfirmed."""
    obs = Observation(mother_id=mother_id, message_id=message_id, symptom=f"possible {label(f.code).lower()}",
                      code=f.code, subject=Subject.unclear, quote=f.quote, source="keyword")  # fmt: skip
    session.add(obs)
    session.flush()
    assert obs.id is not None
    return obs.id


def _named(session: Session, f: Finding) -> str:
    """What to call a finding in a note: the rule label, or her own symptom for "other"."""
    if f.code == "other" and f.observation_id is not None:
        obs = session.get(Observation, f.observation_id)
        if obs is not None and obs.symptom and obs.symptom.lower() != "other":
            return obs.symptom.lower()
        if f.quote:
            return f'"{f.quote}"'

    return label(f.code).lower()


def _reason(f: Finding) -> str:
    if f.source == "keyword":
        return f"{label(f.code)}? Keyword '{f.quote}' in her message; extraction did not confirm it."
    if f.source == "escalation":
        return f"{label(f.code)}: still unclear after a clarifying question (escalated)."
    return f"{label(f.code)}: \"{f.quote or ''}\""


def act(
    assessment: Assessment, *, mother_id: int, message_id: int | None, channel: str, offer_support: bool = True
) -> SafetyOutcome:
    """Alerts, the fixed reply, and extra lines for one assessed message.

    offer_support=False when the reply is not ours to extend (the agent's own tool
    call): then low mood is still flagged, but no call offer or voice note is made."""
    level = assessment.level
    outcome = SafetyOutcome()
    top = _dedupe(assessment.top) if level in (*NOTIFY_LEVELS, "unclear") else []

    with Session(get_engine()) as session:
        mother = session.get(Mother, mother_id)
        assert mother is not None
        for f in top:
            obs_id = f.observation_id
            if f.source == "keyword":
                obs_id = _keyword_observation(session, mother_id, message_id, f)
            alert = flag_for_health_worker(session, mother_id=mother_id, reason=_reason(f),
                                           level=AlertLevel(f.level), rule_id=f.rule_id,
                                           observation_id=obs_id)  # fmt: skip
            outcome.alert_ids.append(alert.id or 0)
        # Monitor rules marked `flag` (low mood): the health worker sees it too; no one else is told.
        watched = _dedupe([f for f in assessment.findings if f.level == "monitor" and f.flag])
        for f in watched:
            alert = flag_for_health_worker(session, mother_id=mother_id, reason=_reason(f), level=AlertLevel.monitor,
                                           rule_id=f.rule_id, observation_id=f.observation_id)  # fmt: skip
            outcome.alert_ids.append(alert.id or 0)
        for baby in assessment.baby:
            alert = flag_for_health_worker(
                session, mother_id=mother_id, level=AlertLevel.urgent, rule_id="BABY-FLAG",
                reason=f"Baby: {baby.get('symptom') or label(baby.get('code', 'other'))}: "
                       f"\"{baby.get('quote') or ''}\". Baby danger-sign rules are v2; please follow up today.",
                observation_id=baby.get("id"),
            )  # fmt: skip
            outcome.alert_ids.append(alert.id or 0)
        support = None
        if offer_support and level != "emergency" and any(f.support == "mood" for f in assessment.findings):
            support = mood.start(session, mother)
            outcome.audio = support.audio
        # An everyday symptom (monitor level, nothing more serious, no low mood, not the baby):
        # say plainly that it is noted where her health worker can see it, and offer a call.
        noted = None
        routine = [f for f in assessment.findings if f.level == "monitor" and not f.support]
        if offer_support and level == "monitor" and routine and support is None and not assessment.baby:
            about = ", ".join(dict.fromkeys(_named(session, f) for f in routine))
            noted = replies.SYMPTOM_NOTED_CALL if mood.offer_call(session, mother, about) else replies.SYMPTOM_NOTED
        contacts = chosen_contacts(session, mother_id) if level in NOTIFY_LEVELS else []
        audit(session, actor="system", action="safety.assessed", mother_id=mother_id,
              detail={**assessment.to_dict(), "message_id": message_id, "alert_ids": outcome.alert_ids})  # fmt: skip
        session.commit()  # alerts are saved before anything is sent
        mother_name = mother.name

    monitor_extras = [f for f in assessment.findings if f.level == "monitor" and f.extra]
    labels_kn = [label(f.code, "kn") for f in top]
    labels_en = [label(f.code) for f in top]

    if level in NOTIFY_LEVELS:
        outcome.notified = _notify(contacts, mother_id=mother_id, mother_name=mother_name,
                                   labels_kn=labels_kn, labels_en=labels_en, level=level or "",
                                   alert_ids=outcome.alert_ids, channel=channel)  # fmt: skip
        extras = [rulebook().extra[f.extra] for f in (*top, *monitor_extras) if f.extra]
        make = replies.safety_emergency if level == "emergency" else replies.safety_urgent
        outcome.reply = make(labels_kn, labels_en, outcome.notified,
                             list(dict.fromkeys(e["kn"] for e in extras)),
                             list(dict.fromkeys(e["en"] for e in extras)))  # fmt: skip
    elif assessment.baby:
        outcome.reply = replies.BABY_CONCERN
    elif level == "unclear" and assessment.ask:
        q = rulebook().clarify[assessment.ask]
        outcome.reply = replies.clarify(q["kn"], q["en"])
        outcome.pending_ask = assessment.ask

    # Fixed extra lines from monitor findings (the Tele-MANAS helpline for low mood).
    # Urgent and emergency replies already include them; any other reply gets them underneath.
    extra_lines = list(dict.fromkeys(
        replies.bilingual(rulebook().extra[f.extra]["kn"], rulebook().extra[f.extra]["en"]) for f in monitor_extras
    ))  # fmt: skip
    if level in NOTIFY_LEVELS and support and support.lines:  # e.g. very low mood: urgent reply + call offer
        outcome.reply = "\n\n".join([outcome.reply or "", *support.lines])
    elif support:
        extra_lines += support.lines
    if noted:
        extra_lines.append(noted)
    if extra_lines and level not in NOTIFY_LEVELS:
        if outcome.reply:
            outcome.reply = "\n\n".join([outcome.reply, *extra_lines])
        else:
            outcome.suffix = "\n\n".join(extra_lines)

    if outcome.reply:
        log.info("safety: %s for mother %s (%s), notified %d contact(s)", level or "baby",
                 mother_id, ", ".join(f.rule_id for f in top) or "BABY-FLAG", len(outcome.notified))  # fmt: skip
    return outcome


def _dedupe(findings: list[Finding]) -> list[Finding]:
    seen: set[str] = set()
    out = []
    for f in findings:
        if f.rule_id not in seen:
            seen.add(f.rule_id)
            out.append(f)
    return out


def _notify(contacts: list[dict[str, Any]], *, mother_id: int, mother_name: str, labels_kn: list[str],
            labels_en: list[str], level: str, alert_ids: list[int], channel: str) -> list[str]:  # fmt: skip
    if not contacts:
        return []
    when = datetime.now(ZoneInfo(get_settings().timezone)).strftime("%I:%M %p").lstrip("0")
    text = replies.contact_alert(mother_name, labels_kn, labels_en, level, when)
    sent: list[dict[str, Any]] = []
    for contact in contacts:
        try:
            get_channel(channel).send(OutgoingMessage(phone=contact["phone"], mother_id=mother_id,
                                                      text=text, kind=MessageKind.safety))  # fmt: skip
            sent.append({"name": contact.get("name"), "phone": contact["phone"],
                         "relation": contact.get("relation"), "at": utcnow().isoformat()})  # fmt: skip
        except Exception:  # one failed contact must not stop the others or her reply
            log.exception("safety: could not alert a contact")
    with Session(get_engine()) as session:
        for alert_id in alert_ids:
            alert = session.get(Alert, alert_id)
            if alert is not None and alert.level.value in NOTIFY_LEVELS:
                alert.notified = sent
                session.add(alert)
        audit(session, actor="system", action="safety.contacts_alerted", mother_id=mother_id,
              detail={"alert_ids": alert_ids, "count": len(sent)})  # fmt: skip
        session.commit()
    return [c["name"] or "your contact" for c in sent]
