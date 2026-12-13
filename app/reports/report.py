"""One-page report: what happened since discharge, for her and (if she shares) her doctor.

    report_data(session, mother_id, categories) -> dict   only the chosen categories
    render_html(data) -> str                              Jinja2
    render_pdf(html) -> bytes                             WeasyPrint (shapes Kannada correctly)
    write_report(session, mother_id, categories, ...) -> Path   PDF saved in settings.reports_dir

Categories are the unit of consent: a category she did not pick for SHARE is never
read from the database for that report, so it cannot leak into the PDF.
Everything comes from her verified plan and her own messages; nothing here is
written by the model.
"""

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlmodel import Session, col, select

from app.agent.context import days_since_delivery, now_local
from app.agent.tools import appointments_data, care_plan_data, medications_data
from app.audit import audit
from app.config import get_settings
from app.models import Alert, AuditLog, DoctorQuestion, Mother, Observation, Subject
from app.safety.redflags import label, rulebook
from app.scheduling.policies import day_en, hm

# key -> (English, Kannada). The order here is the order on the page.
CATEGORIES: dict[str, tuple[str, str]] = {
    "medications": ("Medicines", "ಔಷಧಿಗಳು"),
    "symptoms": ("Symptoms", "ಲಕ್ಷಣಗಳು"),
    "mood": ("Mood and check-ins", "ಮನಸ್ಥಿತಿ"),
    "appointments": ("Check-up visits", "ತಪಾಸಣೆಗಳು"),
    "questions": ("Questions for the doctor", "ವೈದ್ಯರಿಗೆ ಪ್ರಶ್ನೆಗಳು"),
}
MOOD_CODES = {"low_mood", "self_harm_thoughts"}  # reported under "mood", never under "symptoms"
DOCTOR_COPY = "for her doctor"  # write_report purpose for SHARE
WINDOW_DAYS = 14
MAX_ROWS = 8  # keeps the report to one page

_env = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(["html"]),
)


def _when(dt: datetime) -> str:
    return day_en(dt.astimezone(now_local().tzinfo).date())


def _observations(session: Session, mother_id: int, since: datetime, mood: bool) -> list[Observation]:
    rows = session.exec(
        select(Observation)
        .where(Observation.mother_id == mother_id, Observation.created_at >= since,
               Observation.subject != Subject.baby)
        .order_by(col(Observation.created_at))
    ).all()  # fmt: skip
    return [o for o in rows if ((o.code or "other") in MOOD_CODES) == mood]


def _alerts(session: Session, mother_id: int, since: datetime, mood: bool) -> list[dict[str, Any]]:
    out = []
    for alert in session.exec(
        select(Alert).where(Alert.mother_id == mother_id, Alert.created_at >= since).order_by(col(Alert.created_at))
    ).all():
        obs = session.get(Observation, alert.observation_id) if alert.observation_id else None
        if ((obs.code if obs else None) in MOOD_CODES) != mood:
            continue
        out.append({"level": alert.level.value, "reason": alert.reason, "when": _when(alert.created_at),
                    "status": alert.status.value})  # fmt: skip
    return out[-MAX_ROWS:]


def _symptoms(session: Session, mother_id: int, since: datetime) -> dict[str, Any]:
    grouped: dict[str, dict[str, Any]] = {}
    absent: dict[str, str] = {}
    for o in _observations(session, mother_id, since, mood=False):
        if o.source == "checkin":
            continue
        name = label(o.code) if o.code and o.code != "other" else o.symptom.strip().capitalize()
        key = name.lower()  # one row per symptom, however it was written
        if o.negated:
            absent[key] = _when(o.created_at)
            continue
        g = grouped.setdefault(key, {"name": name, "times": 0, "first": _when(o.created_at), "quote": None,
                                     "severity": None})  # fmt: skip
        g["times"] += 1
        g["last"] = _when(o.created_at)
        g["quote"] = o.quote or g["quote"]
        g["severity"] = o.severity if o.severity not in (None, "unknown") else g["severity"]
        absent.pop(key, None)
    return {
        "reported": list(grouped.values())[-MAX_ROWS:],
        "absent": [{"name": n, "when": w} for n, w in absent.items()][-MAX_ROWS:],
        "alerts": _alerts(session, mother_id, since, mood=False),
    }


def _mood(session: Session, mother_id: int, since: datetime) -> dict[str, Any]:
    checkins = session.exec(
        select(AuditLog).where(AuditLog.mother_id == mother_id, AuditLog.action == "checkin.answer",
                               AuditLog.created_at >= since).order_by(col(AuditLog.created_at))
    ).all()  # fmt: skip
    answers = [{"when": _when(a.created_at), "answer": a.detail.get("answer")} for a in checkins]
    return {
        "good": sum(a["answer"] == "good" for a in answers),
        "not_good": sum(a["answer"] == "not_good" for a in answers),
        "recent": answers[-7:],
        "notes": [{"name": label(o.code or "low_mood"), "when": _when(o.created_at), "quote": o.quote}
                  for o in _observations(session, mother_id, since, mood=True) if not o.negated][-MAX_ROWS:],
        "alerts": _alerts(session, mother_id, since, mood=True),
    }  # fmt: skip


def _medications(session: Session, mother_id: int) -> list[dict[str, Any]]:
    data = medications_data(session, mother_id) or {"medications": []}
    return [{"name": m["name"], "dose": m["dose"], "instructions": m["instructions"],
             "times": ", ".join(hm(t["time"]) for t in m["times"]) or "only when needed",
             "until": day_en(m["end_date"]) if m["end_date"] else "until the doctor says",
             "running": m["course_running_today"]}
            for m in data["medications"]]  # fmt: skip


VISIT_STATUS = {"done": "attended", "missed": "missed", "rescheduled": "rescheduled", "cancelled": "cancelled"}


def _appointments(session: Session, mother_id: int) -> list[dict[str, Any]]:
    """Her visits. A past visit she did not confirm says so; a missed one is highlighted."""
    data = appointments_data(session, mother_id) or {"appointments": []}
    rows = []
    for a in data["appointments"]:
        upcoming = a["days_from_today"] >= 0
        status = VISIT_STATUS.get(a["status"]) or ("scheduled" if upcoming else "not confirmed")
        rows.append({"title": a["title"], "date": day_en(a["date"]), "time": hm(a["time"]) if a["time"] else "",
                     "location": a["location"] or "", "status": status, "missed": a["status"] == "missed",
                     "upcoming": upcoming and a["status"] == "scheduled"})  # fmt: skip
    return rows


def _questions(session: Session, mother_id: int) -> list[dict[str, str]]:
    rows = session.exec(
        select(DoctorQuestion).where(DoctorQuestion.mother_id == mother_id, col(DoctorQuestion.answered_at).is_(None))
        .order_by(col(DoctorQuestion.created_at))
    ).all()  # fmt: skip
    return [{"question": q.question, "when": _when(q.created_at)} for q in rows][-MAX_ROWS:]


def report_data(session: Session, mother_id: int, categories: list[str]) -> dict[str, Any]:
    """Everything the report shows, for the chosen categories only."""
    mother = session.get(Mother, mother_id)
    if mother is None:
        raise ValueError(f"no mother {mother_id}")
    chosen = [c for c in CATEGORIES if c in set(categories)]
    now = now_local()
    since = now - timedelta(days=WINDOW_DAYS)
    plan = care_plan_data(session, mother_id) or {}
    delivery = plan.get("delivery", {})
    data: dict[str, Any] = {
        "name": mother.name,
        "age": mother.age,
        "delivery_date": day_en(mother.delivery_date) if mother.delivery_date else delivery.get("date"),
        "delivery_type": delivery.get("type") or (mother.delivery_type.value.replace("_", "-")
                                                  if mother.delivery_type else None),
        "day": days_since_delivery(mother),
        "hospital": delivery.get("hospital") or mother.delivery_hospital,
        "verified_by": plan.get("verified_by"),
        "generated": now.strftime("%d %B %Y, %I:%M %p IST"),
        "window_days": WINDOW_DAYS,
        "categories": [(c, *CATEGORIES[c]) for c in chosen],
        "rules_label": rulebook().label,
    }  # fmt: skip
    builders = {
        "medications": lambda: _medications(session, mother_id),
        "symptoms": lambda: _symptoms(session, mother_id, since),
        "mood": lambda: _mood(session, mother_id, since),
        "appointments": lambda: _appointments(session, mother_id),
        "questions": lambda: _questions(session, mother_id),
    }
    for category in chosen:  # an unshared category is never even read
        data[category] = builders[category]()
    return data


def render_html(data: dict[str, Any], *, for_doctor: bool = False) -> str:
    """`for_doctor`: the SHARE copy, which says she chose what it shows."""
    return _env.get_template("report.html").render(r=data, for_doctor=for_doctor)


def render_pdf(html: str) -> bytes:
    from weasyprint import HTML  # imported here: loading pango takes a moment

    return HTML(string=html).write_pdf()


def write_report(session: Session, mother_id: int, categories: list[str], *, actor: str, purpose: str) -> Path:
    """Build the PDF and save it under a random name. Audited (never its contents).
    purpose "for her doctor" marks the SHARE copy. Caller commits."""
    folder = get_settings().reports_dir
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid4().hex}.pdf"
    data = report_data(session, mother_id, categories)
    path.write_bytes(render_pdf(render_html(data, for_doctor=purpose == DOCTOR_COPY)))
    audit(session, actor=actor, action="report.generated", mother_id=mother_id,
          detail={"categories": [c for c, *_ in data["categories"]], "purpose": purpose, "file": path.name})  # fmt: skip
    return path
