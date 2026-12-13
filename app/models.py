"""Database tables (SQLModel). Every table in the scope is created from Phase 1,
so later phases need no migrations.

Conventions:
- Event timestamps (`created_at`, `given_at`, ...) are timezone-aware UTC. SQLModel
  rejects naive datetimes and returns aware UTC on read. Use `utcnow()`.
- Plan dates/times (medicine times, appointment dates) are IST wall-clock values,
  exactly as written on the discharge papers.
- DB enum members are lowercase so plain strings ("paused") and enum members
  both round-trip through SQLAlchemy.
- JSON columns are not change-tracked in place: reassign the list/dict to save.
"""

from datetime import UTC, date, datetime, time
from enum import StrEnum
from typing import Any

from sqlalchemy import UniqueConstraint
from sqlmodel import JSON, Field, SQLModel


def utcnow() -> datetime:
    """Current time, timezone-aware UTC."""
    return datetime.now(UTC)


# ---------------------------------------------------------------- enums


class MotherStatus(StrEnum):
    pending = "pending"  # registered from discharge papers; plan not approved or no consent yet
    active = "active"
    paused = "paused"
    stopped = "stopped"


class DeliveryType(StrEnum):
    vaginal = "vaginal"
    assisted = "assisted"
    c_section = "c_section"


class PlanStatus(StrEnum):
    draft = "draft"  # read by Gemini, waiting for a health worker
    verified = "verified"  # approved; the only status that reaches the mother
    rejected = "rejected"  # discarded by a health worker


class AppointmentStatus(StrEnum):
    scheduled = "scheduled"
    done = "done"
    missed = "missed"
    rescheduled = "rescheduled"
    cancelled = "cancelled"


class Direction(StrEnum):
    inbound = "inbound"
    outbound = "outbound"


class MessageKind(StrEnum):
    inbound = "inbound"  # anything she sends
    reply = "reply"  # agent / fallback answer to her message
    command = "command"  # reply to HELP, PAUSE, ...
    safety = "safety"  # fixed safety reply; always sent, even when paused
    reminder = "reminder"
    checkin = "checkin"
    support = "support"  # a small step on the days after she said she feels low
    health_worker = "health_worker"  # written by a health worker on the dashboard (a person, not Aaroh)
    report = "report"
    consent = "consent"
    system = "system"


class Subject(StrEnum):
    mother = "mother"
    baby = "baby"
    unclear = "unclear"


class AlertLevel(StrEnum):
    emergency = "emergency"
    urgent = "urgent"
    monitor = "monitor"
    unclear = "unclear"


class AlertStatus(StrEnum):
    open = "open"
    acknowledged = "acknowledged"
    resolved = "resolved"


# ---------------------------------------------------------------- tables


class Mother(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    phone: str = Field(unique=True, index=True)  # E.164, e.g. +91XXXXXXXXXX
    name: str
    language: str = "kn"
    age: int | None = None
    district: str | None = None

    # Delivery details
    delivery_date: date | None = None
    delivery_type: DeliveryType | None = None
    delivery_hospital: str | None = None
    baby_birth_weight_g: int | None = None

    status: MotherStatus = MotherStatus.active
    channel: str = "simulator"  # where she last wrote from: "simulator" | "whatsapp"
    onboarding_step: str | None = None  # consent -> reminders -> checkins -> contact -> None
    checkin_pending_at: datetime | None = None  # a check-in question waiting for her answer
    pending_action: str | None = None  # "share" (what to share) | "call_offer" (send 1 for a call)
    support_from: date | None = None  # she said she feels low: small steps on the days after

    # Preferences (IST wall-clock). Medicine reminders are grouped into these two.
    morning_reminder_time: time = time(8, 0)
    evening_reminder_time: time = time(20, 0)
    checkin_enabled: bool = False  # check-ins are opt-in
    checkin_time: time | None = time(18, 0)
    checkin_every_days: int = 1  # becomes 2 after 5 "good" replies in a row
    good_streak: int = 0

    last_inbound_at: datetime | None = None  # for the WhatsApp 24-hour window
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Consent(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    mother_id: int = Field(foreign_key="mother.id", index=True)
    wording_version: str = "v1"  # which consent message she agreed to (replies.CONSENT_VERSION)
    given_at: datetime = Field(default_factory=utcnow)
    revoked_at: datetime | None = None

    share_with_doctor: bool = False
    # e.g. ["medications", "symptoms", "mood", "appointments", "questions"]
    shared_categories: list[str] = Field(default_factory=list, sa_type=JSON)
    # [{"name": ..., "phone": ..., "relation": ...}] — the only people alerts go to
    emergency_contacts: list[dict[str, Any]] = Field(default_factory=list, sa_type=JSON)


class CarePlan(SQLModel, table=True):
    __tablename__ = "care_plan"

    id: int | None = Field(default=None, primary_key=True)
    mother_id: int = Field(foreign_key="mother.id", index=True)
    status: PlanStatus = PlanStatus.draft  # only `verified` plans reach the mother

    delivery: dict[str, Any] = Field(default_factory=dict, sa_type=JSON)
    risk_factors: list[str] = Field(default_factory=list, sa_type=JSON)
    instructions: list[str] = Field(default_factory=list, sa_type=JSON)
    warning_signs: list[str] = Field(default_factory=list, sa_type=JSON)

    extraction: dict[str, Any] | None = Field(default=None, sa_type=JSON)  # raw Gemini output
    uncertain_fields: list[str] = Field(default_factory=list, sa_type=JSON)
    source_photos: list[str] = Field(default_factory=list, sa_type=JSON)  # deleted once verified

    verified_by: str | None = None
    verified_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)


class Medication(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    mother_id: int = Field(foreign_key="mother.id", index=True)
    care_plan_id: int | None = Field(default=None, foreign_key="care_plan.id", index=True)
    name: str
    dose: str  # e.g. "1 tablet (500 mg)"
    purpose: str | None = None  # e.g. "iron", "pain relief"
    times: list[str] = Field(default_factory=list, sa_type=JSON)  # IST "HH:MM"
    instructions: str | None = None  # e.g. "after food"
    start_date: date | None = None
    end_date: date | None = None  # None = until the doctor says otherwise
    active: bool = True


class Appointment(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    mother_id: int = Field(foreign_key="mother.id", index=True)
    care_plan_id: int | None = Field(default=None, foreign_key="care_plan.id", index=True)
    title: str
    kind: str = "other"  # "stitch_check", "postnatal_6_week", ...
    scheduled_date: date
    scheduled_time: time | None = None  # IST
    location: str | None = None
    notes: str | None = None
    status: AppointmentStatus = AppointmentStatus.scheduled


class Message(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    mother_id: int | None = Field(default=None, foreign_key="mother.id", index=True)
    phone: str = Field(index=True)
    direction: Direction
    channel: str  # "simulator" | "whatsapp"
    kind: MessageKind = MessageKind.inbound
    body: str = ""
    media_type: str | None = None
    attachment: str | None = None  # file name of a generated PDF in settings.reports_dir
    service_initiated: bool = False  # counts toward the 3-a-day limit (safety excluded)
    external_id: str | None = None  # e.g. WhatsApp message id (wamid...)
    created_at: datetime = Field(default_factory=utcnow, index=True)


class Observation(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    mother_id: int = Field(foreign_key="mother.id", index=True)
    message_id: int | None = Field(default=None, foreign_key="message.id")
    symptom: str
    code: str | None = None  # symptom code from app/safety/rules.yaml
    subject: Subject = Subject.mother
    negated: bool = False
    severity: str | None = None
    confidence: float | None = None
    quote: str | None = None  # her exact words
    source: str = "extraction"  # "extraction" | "keyword" | "checkin" | "agent"
    created_at: datetime = Field(default_factory=utcnow, index=True)


class Alert(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    mother_id: int = Field(foreign_key="mother.id", index=True)
    observation_id: int | None = Field(default=None, foreign_key="observation.id")
    level: AlertLevel  # set by fixed rules only, never by the model
    rule_id: str | None = None
    reason: str
    notified: list[dict[str, Any]] = Field(default_factory=list, sa_type=JSON)
    status: AlertStatus = AlertStatus.open
    created_at: datetime = Field(default_factory=utcnow, index=True)
    contacted_at: datetime | None = None  # a health worker messaged her about it (dashboard)
    contacted_by: str | None = None
    resolution: str | None = None  # the outcome picked when resolving, e.g. "spoke to her, she is okay"
    resolved_at: datetime | None = None


class AuditLog(SQLModel, table=True):
    __tablename__ = "audit_log"

    id: int | None = Field(default=None, primary_key=True)
    mother_id: int | None = Field(default=None, foreign_key="mother.id", index=True)
    actor: str  # "mother" | "agent" | "system" | "health_worker" | "doctor"
    action: str = Field(index=True)  # e.g. "command.pause", "tool.get_care_plan"
    detail: dict[str, Any] = Field(default_factory=dict, sa_type=JSON)
    created_at: datetime = Field(default_factory=utcnow, index=True)


class DoctorQuestion(SQLModel, table=True):
    """A question she wants to ask her doctor; goes into the pre-visit report."""

    __tablename__ = "doctor_question"

    id: int | None = Field(default=None, primary_key=True)
    mother_id: int = Field(foreign_key="mother.id", index=True)
    question: str
    asked_in_message_id: int | None = Field(default=None, foreign_key="message.id")
    answered_at: datetime | None = None  # set when the doctor addresses it
    created_at: datetime = Field(default_factory=utcnow, index=True)


class ScheduledSend(SQLModel, table=True):
    """One row per scheduled message slot, so a reminder is never sent twice
    (restarts, overlapping ticks) and held messages are visible."""

    __tablename__ = "scheduled_send"
    __table_args__ = (UniqueConstraint("mother_id", "key"),)

    id: int | None = Field(default=None, primary_key=True)
    mother_id: int = Field(foreign_key="mother.id", index=True)
    key: str  # e.g. "med-morning-2026-12-12", "appt-3-day-before", "checkin-2026-12-12"
    kind: str  # MessageKind value
    status: str  # "sent" | "held_daily_limit" | "held_24h_window" | "failed"
    detail: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
