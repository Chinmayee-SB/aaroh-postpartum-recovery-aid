"""Reminders, check-ins and small support steps. A background job runs `tick()` every minute.

For each mother who is active, has finished onboarding and has a verified plan:
  policies.due_messages()  -> what is due now (morning / evening reminder, check-in)
  skip keys already in scheduled_send (never send a slot twice)
  policies.apply_daily_limit() -> at most 3 service-started messages a day (safety excluded)
  send on her channel; record the outcome in scheduled_send.

Texts come from fixed templates filled from her verified plan, not from the model.
Paused, stopped and pending mothers get nothing. Safety replies never pass through here.
"""

import logging
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select

from app.agent.context import now_local, spoken_name
from app.audit import audit
from app.channels import get_channel
from app.channels.base import OutgoingMessage, OutsideWindowError
from app.config import get_settings
from app.db import get_engine
from app.models import (
    Appointment,
    AppointmentStatus,
    CarePlan,
    Direction,
    Medication,
    Message,
    MessageKind,
    Mother,
    MotherStatus,
    PlanStatus,
    ScheduledSend,
    utcnow,
)
from app.scheduling.policies import ApptView, MedView, MotherView, Planned, apply_daily_limit, due_messages

log = logging.getLogger(__name__)


def _tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def sent_today(session: Session, mother_id: int, day: date) -> int:
    """Service-started messages already sent on her local `day` (safety excluded)."""
    start = datetime.combine(day, datetime.min.time(), _tz())
    return session.exec(
        select(func.count()).select_from(Message).where(
            Message.mother_id == mother_id,
            Message.direction == Direction.outbound,
            col(Message.service_initiated).is_(True),
            Message.kind != MessageKind.safety,
            Message.created_at >= start,
            Message.created_at < start + timedelta(days=1),
        )
    ).one()  # fmt: skip


def _last_checkin_day(session: Session, mother_id: int) -> date | None:
    row = session.exec(
        select(ScheduledSend).where(ScheduledSend.mother_id == mother_id, ScheduledSend.kind == "checkin",
                                    ScheduledSend.status == "sent")
        .order_by(col(ScheduledSend.key).desc())
    ).first()  # fmt: skip
    return date.fromisoformat(row.key.removeprefix("checkin-")) if row else None


def _views(session: Session, mother: Mother) -> tuple[MotherView, list[MedView], list[ApptView]] | None:
    plan = session.exec(
        select(CarePlan).where(CarePlan.mother_id == mother.id, CarePlan.status == PlanStatus.verified)
        .order_by(col(CarePlan.verified_at).desc())
    ).first()  # fmt: skip
    if plan is None:  # only verified plans generate messages
        return None
    meds = session.exec(
        select(Medication).where(Medication.care_plan_id == plan.id, col(Medication.active).is_(True))
    ).all()
    appts = session.exec(
        select(Appointment).where(Appointment.mother_id == mother.id,
                                  Appointment.status == AppointmentStatus.scheduled)
    ).all()  # fmt: skip
    view = MotherView(spoken_name(mother.name), mother.morning_reminder_time, mother.evening_reminder_time,
                      mother.checkin_enabled, mother.checkin_time, mother.checkin_every_days,
                      mother.support_from)  # fmt: skip
    return (
        view,
        [MedView(m.name, m.dose, tuple(m.times), m.instructions, m.start_date, m.end_date) for m in meds],
        [ApptView(a.id or 0, a.title, a.scheduled_date, a.scheduled_time, a.location) for a in appts],
    )


def _claim(mother_id: int, item: Planned, status: str, detail: str | None = None) -> int | None:
    """Insert the slot's row. None if another tick already has it (unique mother+key)."""
    with Session(get_engine()) as session:
        row = ScheduledSend(mother_id=mother_id, key=item.key, kind=item.kind.value, status=status, detail=detail)
        session.add(row)
        try:
            session.commit()
        except IntegrityError:
            return None
        return row.id


def _finish(row_id: int, status: str, detail: str | None = None) -> None:
    with Session(get_engine()) as session:
        row = session.get(ScheduledSend, row_id)
        assert row is not None
        row.status, row.detail = status, detail
        session.add(row)
        session.commit()


def _send(mother: Mother, item: Planned) -> str:
    row_id = _claim(mother.id or 0, item, "sending")
    if row_id is None:
        return "duplicate"
    try:
        get_channel(mother.channel).send(
            OutgoingMessage(phone=mother.phone, mother_id=mother.id, text=item.text, kind=item.kind,
                            service_initiated=True)  # fmt: skip
        )
    except OutsideWindowError as exc:
        _finish(row_id, "held_24h_window", str(exc))
        return "held_24h_window"
    except Exception as exc:
        log.exception("scheduler: %s not sent", item.key)
        _finish(row_id, "failed", f"{type(exc).__name__}: {str(exc)[:200]}")
        return "failed"
    _finish(row_id, "sent")
    if item.pending:  # her next "1" / "2" answers this message (read by code)
        with Session(get_engine()) as session:
            fresh = session.get(Mother, mother.id)
            assert fresh is not None
            if fresh.pending_action is None:
                fresh.pending_action = item.pending
                session.add(fresh)
                session.commit()
    if item.kind == MessageKind.checkin:
        with Session(get_engine()) as session:
            fresh = session.get(Mother, mother.id)
            assert fresh is not None
            fresh.checkin_pending_at = utcnow()
            session.add(fresh)
            session.commit()
    return "sent"


def tick(now: datetime | None = None) -> list[dict[str, Any]]:
    """Send whatever is due at `now` (IST; default: the real time). Safe to run often
    and concurrently: each slot is claimed once. Returns what happened, for logs/tests."""
    now = now.astimezone(_tz()) if now else now_local()
    limit = get_settings().max_daily_messages
    results: list[dict[str, Any]] = []

    with Session(get_engine()) as session:
        mothers = session.exec(
            select(Mother).where(Mother.status == MotherStatus.active, col(Mother.onboarding_step).is_(None))
        ).all()
        work: list[tuple[Mother, list[Planned], int]] = []
        for mother in mothers:
            views = _views(session, mother)
            if views is None:
                continue
            view, meds, appts = views
            planned = due_messages(view, meds, appts, now, _last_checkin_day(session, mother.id or 0),
                                   awaiting_answer=mother.pending_action is not None or mother.checkin_pending_at is not None,
                                   visit_pending=(mother.pending_action or "").startswith("visit:"))  # fmt: skip
            done = set(session.exec(select(ScheduledSend.key).where(ScheduledSend.mother_id == mother.id)).all())
            planned = [p for p in planned if p.key not in done]
            if planned:
                work.append((mother, planned, sent_today(session, mother.id or 0, now.date())))
            session.expunge(mother)

    for mother, planned, already in work:
        to_send, held = apply_daily_limit(planned, already, limit)
        for item in held:
            if _claim(mother.id or 0, item, "held_daily_limit", f"{already} already sent today") is not None:
                results.append({"mother_id": mother.id, "key": item.key, "result": "held_daily_limit"})
        for item in sorted(to_send, key=lambda p: p.pending is not None):  # a question goes last, under the reminder
            results.append({"mother_id": mother.id, "key": item.key, "result": _send(mother, item)})

    if results:
        log.info("scheduler: %s", ", ".join(f"{r['key']}={r['result']}" for r in results))
        with Session(get_engine()) as session:
            for r in results:
                audit(session, actor="system", action=f"scheduler.{r['result']}", mother_id=r["mother_id"],
                      detail={"key": r["key"], "at": now.isoformat(timespec="minutes")})  # fmt: skip
            session.commit()
    return results


# ---------------------------------------------------------------- background job

_scheduler: BackgroundScheduler | None = None


def _safe_tick() -> None:
    try:
        tick()
    except Exception:
        log.exception("scheduler tick failed")


def start() -> None:
    """Start the every-minute job. Single uvicorn process only, so jobs never run twice
    (and the unique slot keys make a double run harmless anyway)."""
    global _scheduler
    if _scheduler is not None:
        return
    _scheduler = BackgroundScheduler(timezone=_tz())
    _scheduler.add_job(_safe_tick, "interval", minutes=1, id="tick", max_instances=1, coalesce=True,
                       next_run_time=datetime.now(_tz()) + timedelta(seconds=5))  # fmt: skip
    _scheduler.start()
    log.info("scheduler: started (every minute)")


def stop() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
