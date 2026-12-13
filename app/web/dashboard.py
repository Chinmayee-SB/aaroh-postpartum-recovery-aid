"""Health-worker dashboard: discharge upload and plan verification.

    GET  /dashboard                         mothers and their plan status
    GET  /dashboard/discharge/new           upload form
    POST /dashboard/discharge               register her + photos, start reading (background)
    POST /dashboard/discharge/sample        same, with the bundled synthetic papers (demo)
    GET  /dashboard/sample/{file}           the synthetic sample photos
    GET  /dashboard/plans/{id}              side-by-side verification page
    GET  /dashboard/plans/{id}/panel        right-hand panel (polled while Gemini reads)
    GET  /dashboard/plans/{id}/photos/{n}   one of the plan's photos (only while kept)
    POST /dashboard/plans/{id}/retry        read again after a Gemini failure
    POST /dashboard/plans/{id}/approve      validate the edited plan and resume the graph
    POST /dashboard/plans/{id}/reject       discard the plan (photos deleted)
    POST /dashboard/plans/{id}/consent      send the consent message again (pending / stopped)
    POST /dashboard/scheduler/run           demo: run reminders as if it were HH:MM today
    GET  /dashboard/mothers/{id}            her page: alerts and the reports made for her
    POST /dashboard/mothers/{id}/report     make her full report (audited) and open it
    GET  /dashboard/mothers/{id}/report/view her report, live, shown on her page (audited)
    POST /dashboard/alerts/{id}/message     a health worker messages her about an alert (her channel)
    POST /dashboard/alerts/{id}/{action}    acknowledge / resolve (with an outcome) an alert

The home page lists open red flags first (emergency, urgent, unclear, monitor).
"""

import io
import logging
import re
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError
from sqlmodel import Session, col, select

from app.agent.discharge_graph import decide, start_reading
from app.agent.discharge_graph import reject as reject_node
from app.agent.context import today_local
from app.agent import replies
from app.agent.onboarding import consent_status, send_consent
from app.channels import get_channel
from app.channels.base import OutgoingMessage, OutsideWindowError
from app.scheduling import scheduler
from app.config import get_settings
from app.audit import audit
from app.db import get_engine, get_session
from app.models import (
    Alert,
    AlertLevel,
    AlertStatus,
    AuditLog,
    CarePlan,
    MessageKind,
    Mother,
    MotherStatus,
    PlanStatus,
    utcnow,
)
from app.pipelines.discharge import PlanDraft, errors_by_field
from app.web.common import templates

router = APIRouter(prefix="/dashboard", tags=["dashboard"])
log = logging.getLogger(__name__)
templates.env.globals["health_worker_hello"] = replies.health_worker_hello  # prefilled, editable

_IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
_MAX_PHOTO_BYTES = 10 * 1024 * 1024
_MAX_PHOTOS = 4
_LIST_FIELDS = ("risk_factors", "instructions", "warning_signs")

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "data" / "synthetic" / "discharge"
SAMPLE_FILES = ("shwetha_summary.jpg", "shwetha_prescription.jpg")
SAMPLE_MOTHER = ("Shwetha (synthetic)", "+910000000003")  # not a real number
CHANNELS = {"simulator": "Chat simulator", "whatsapp": "WhatsApp"}
# What a health worker can pick when she resolves an alert (shown on the alert afterwards).
RESOLUTIONS = (
    "Spoke to her: she is okay",
    "Visited her at home",
    "Referred her to the hospital",
    "Already being cared for",
    "Not needed (false alarm)",
)
MAX_HEALTH_WORKER_TEXT = 1000
LEVEL_ORDER = {AlertLevel.emergency: 0, AlertLevel.urgent: 1, AlertLevel.unclear: 2, AlertLevel.monitor: 3}
# An emergency or urgent alert no one has opened for this long is overdue: it goes to the
# top, in red, with how long she has been waiting. (Nobody else is messaged: v2 escalation.)
OVERDUE_AFTER_MIN = {AlertLevel.emergency: 10, AlertLevel.urgent: 30}


def waiting_minutes(alert: Alert, now: datetime | None = None) -> int | None:
    """Minutes an unopened emergency/urgent alert has waited; None if it is not watched."""
    if alert.status != AlertStatus.open or AlertLevel(alert.level) not in OVERDUE_AFTER_MIN:
        return None
    created = alert.created_at if alert.created_at.tzinfo else alert.created_at.replace(tzinfo=UTC)
    return max(0, int(((now or utcnow()) - created).total_seconds() // 60))


def is_overdue(alert: Alert, now: datetime | None = None) -> bool:
    minutes = waiting_minutes(alert, now)
    return minutes is not None and minutes >= OVERDUE_AFTER_MIN[AlertLevel(alert.level)]


def waited(minutes: int) -> str:
    """47 -> '47 min', 125 -> '2 h 5 min', 3000 -> '2 days'."""
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 24 * 60:
        return f"{minutes // 60} h {minutes % 60} min" if minutes % 60 else f"{minutes // 60} h"
    return f"{minutes // (24 * 60)} day{'s' if minutes >= 48 * 60 else ''}"


templates.env.tests["overdue"] = is_overdue
templates.env.globals.update(waiting_minutes=waiting_minutes, is_overdue=is_overdue, waited=waited,
                             overdue_after=lambda a: OVERDUE_AFTER_MIN.get(AlertLevel(a.level), 0))  # fmt: skip
# Shown disabled and labelled; none of these pretends to work.
COMING_IN_V2 = (
    "Nurse voice-note input",
    "Family support circle (tells her family how to help)",
    "Kannada voice replies",
    "Baby danger signs",
    "More languages",
    "Offline mode for ASHAs",
    "ABHA integration",
)


# ---------------------------------------------------------------- helpers


def normalise_phone(raw: str) -> str | None:
    """'98450 12345' / '919845012345' / '+91 98450-12345' -> '+919845012345'."""
    digits = re.sub(r"[^\d+]", "", raw.strip())
    if digits.startswith("+"):
        number = digits
    elif len(digits) == 10:
        number = "+91" + digits
    elif len(digits) == 12 and digits.startswith("91"):
        number = "+" + digits
    else:
        return None
    return number if re.fullmatch(r"\+\d{10,15}", number) else None


def _plan_or_404(session: Session, plan_id: int) -> tuple[CarePlan, Mother]:
    plan = session.get(CarePlan, plan_id)
    if plan is None:
        raise HTTPException(404, "Plan not found")
    mother = session.get(Mother, plan.mother_id)
    assert mother is not None
    return plan, mother


def plan_stage(plan: CarePlan) -> str:
    """reading | failed | review | verified | rejected"""
    if plan.status == PlanStatus.verified:
        return "verified"
    if plan.status == PlanStatus.rejected:
        return "rejected"
    if not plan.extraction:
        return "reading"
    return "failed" if "error" in plan.extraction else "review"


async def _read_photo(upload: UploadFile) -> tuple[bytes, str]:
    content_type = (upload.content_type or "").split(";")[0].strip()
    if content_type not in _IMAGE_TYPES:
        raise HTTPException(415, f"{upload.filename}: please upload JPEG, PNG or WebP photos.")
    data = await upload.read(_MAX_PHOTO_BYTES + 1)
    if len(data) > _MAX_PHOTO_BYTES:
        raise HTTPException(413, f"{upload.filename}: photo is too large (10 MB max).")
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.verify()  # a real image, not just a renamed file
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(415, f"{upload.filename}: not a readable image.") from exc
    return data, _IMAGE_TYPES[content_type]


def form_to_draft(form: dict[str, list[str]]) -> tuple[dict[str, Any], dict[str, dict[int, int]]]:
    """Flat form fields ("medications.2.name") -> nested draft dict.

    Rows ticked "remove", and new rows left blank, are dropped. Returns the
    old->new row numbers too, so highlights stay on the right rows.
    """
    draft: dict[str, Any] = {"delivery": {}}
    rows: dict[str, dict[int, dict[str, str]]] = {"medications": {}, "appointments": {}}
    for key, values in form.items():
        value = values[-1] if values else ""
        parts = key.split(".")
        if parts[0] == "delivery" and len(parts) == 2:
            draft["delivery"][parts[1]] = value
        elif parts[0] in rows and len(parts) == 3 and parts[1].isdigit():
            rows[parts[0]].setdefault(int(parts[1]), {})[parts[2]] = value
        elif key == "mother_name" or key in _LIST_FIELDS:
            draft[key] = value

    renumbered: dict[str, dict[int, int]] = {}
    for section, by_index in rows.items():
        kept: list[dict[str, str]] = []
        renumbered[section] = {}
        for old_index in sorted(by_index):
            row = by_index[old_index]
            if row.pop("remove", None):
                continue
            if not any(v.strip() for k, v in row.items() if k not in ("kind", "start_date")):
                continue  # an empty "add" row
            renumbered[section][old_index] = len(kept)
            kept.append(row)
        draft[section] = kept
    return draft, renumbered


def _renumber(keys: dict[str, str], renumbered: dict[str, dict[int, int]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, reason in keys.items():
        parts = key.split(".")
        if parts[0] in renumbered and len(parts) >= 2 and parts[1].isdigit():
            new = renumbered[parts[0]].get(int(parts[1]))
            if new is None:
                continue  # that row was removed
            parts[1] = str(new)
        out[".".join(parts)] = reason
    return out


def _panel_context(plan: CarePlan, mother: Mother, **extra: Any) -> dict[str, Any]:
    extraction = plan.extraction or {}
    with Session(get_engine()) as session:
        consent = consent_status(session, mother.id or 0)
    context = {
        "plan": plan,
        "mother": mother,
        "consent": consent,
        "channels": CHANNELS,
        "stage": plan_stage(plan),
        "draft": extraction.get("approved") or extraction.get("draft"),
        "uncertain": extraction.get("uncertain", {}),
        "errors": {},
        "verified_by": "",
    }
    context.update(extra)
    return context


def _panel(request: Request, plan: CarePlan, mother: Mother, **extra: Any) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "dashboard/_plan_panel.html", _panel_context(plan, mother, **extra)
    )


class RegistrationError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def register_discharge(session: Session, name: str, number: str, images: list[tuple[bytes, str]],
                       channel: str = "simulator") -> int:
    """Create (or reuse) the mother as `pending`, save the photos, and add a draft plan.
    `channel` is where her consent message and reminders go until she writes from elsewhere."""
    mother = session.exec(select(Mother).where(Mother.phone == number)).first()
    if mother is not None:
        plans = session.exec(select(CarePlan).where(CarePlan.mother_id == mother.id)).all()
        if any(p.status == PlanStatus.verified for p in plans):
            raise RegistrationError(f"{mother.name} ({number}) already has a verified plan. "
                                    "Updating a plan is coming in v2.", 409)  # fmt: skip
        if any(p.status == PlanStatus.draft for p in plans):
            raise RegistrationError(f"{mother.name} ({number}) already has papers waiting for review.", 409)
        mother.name = name
    else:
        mother = Mother(phone=number, name=name, status=MotherStatus.pending)
    mother.channel = channel
    session.add(mother)
    session.flush()
    assert mother.id is not None

    folder = get_settings().uploads_dir / "discharge"
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for data, suffix in images:
        path = folder / f"{uuid4().hex}{suffix}"  # random name; never the uploaded filename
        path.write_bytes(data)
        paths.append(str(path))

    plan = CarePlan(mother_id=mother.id, status=PlanStatus.draft, source_photos=paths)
    session.add(plan)
    audit(session, actor="health_worker", action="discharge.uploaded", mother_id=mother.id,
          detail={"photos": len(paths)})  # fmt: skip
    session.commit()
    assert plan.id is not None
    return plan.id


# ---------------------------------------------------------------- pages


@router.get("", response_class=HTMLResponse)
def home(request: Request, session: Session = Depends(get_session)) -> HTMLResponse:
    return _home(request, session)


def _home(request: Request, session: Session, ran: list[dict[str, Any]] | None = None,
          ran_at: str | None = None) -> HTMLResponse:
    """Mothers list; `ran` = results of a demo scheduler run, shown on top."""
    mothers = session.exec(select(Mother).order_by(col(Mother.created_at).desc())).all()
    alerts = needs_attention(session)
    names = {m.id: m.name for m in mothers}
    worst: dict[int, int] = {}  # mother -> her most serious open alert
    for alert in alerts:
        worst.setdefault(alert.mother_id, LEVEL_ORDER[AlertLevel(alert.level)])
    rows = []
    for mother in mothers:
        plan = session.exec(
            select(CarePlan)
            .where(CarePlan.mother_id == mother.id)
            .order_by(col(CarePlan.created_at).desc(), col(CarePlan.id).desc())
        ).first()
        rows.append({"mother": mother, "plan": plan, "stage": plan_stage(plan) if plan else None,
                     "flags": sum(1 for a in alerts if a.mother_id == mother.id)})  # fmt: skip
    rows.sort(key=lambda r: worst.get(r["mother"].id, len(LEVEL_ORDER)))  # stable: newest first otherwise
    return templates.TemplateResponse(
        request, "dashboard/home.html",
        {"rows": rows, "ran": ran, "ran_at": ran_at, "alerts": alerts, "names": names, "v2": COMING_IN_V2,
         "phones": {m.id: m.phone for m in mothers}, "resolved": recently_resolved(session),
         "resolutions": RESOLUTIONS, "contact": request.query_params.get("contact"), "today": today_local()},
    )  # fmt: skip


def recently_resolved(session: Session, mother_id: int | None = None, limit: int = 8) -> list[Alert]:
    query = select(Alert).where(Alert.status == AlertStatus.resolved)
    if mother_id is not None:
        query = query.where(Alert.mother_id == mother_id)
    return list(session.exec(query.order_by(col(Alert.resolved_at).desc(), col(Alert.id).desc()).limit(limit)).all())


def needs_attention(session: Session, mother_id: int | None = None) -> list[Alert]:
    """Alerts not yet resolved: overdue first, then most serious, then newest."""
    query = select(Alert).where(Alert.status != AlertStatus.resolved)
    if mother_id is not None:
        query = query.where(Alert.mother_id == mother_id)
    alerts = session.exec(query.order_by(col(Alert.created_at).desc())).all()
    now = utcnow()
    return sorted(alerts, key=lambda a: (not is_overdue(a, now), LEVEL_ORDER[AlertLevel(a.level)]))


def _new_form(request: Request, error: str | None, form: dict[str, str], status: int = 200) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "dashboard/new_discharge.html",
        {"error": error, "form": form, "channels": CHANNELS, "sample": SAMPLE_MOTHER}, status_code=status,
    )  # fmt: skip


@router.get("/discharge/new", response_class=HTMLResponse)
def new_discharge(request: Request) -> HTMLResponse:
    return _new_form(request, None, {})


@router.post("/discharge")
async def create_discharge(
    request: Request,
    background_tasks: BackgroundTasks,
    name: str = Form(""),
    phone: str = Form(""),
    channel: str = Form("simulator"),
    photos: list[UploadFile] | None = None,
    session: Session = Depends(get_session),
) -> Response:
    form = {"name": name, "phone": phone, "channel": channel}

    def fail(message: str, status: int = 400) -> HTMLResponse:
        return _new_form(request, message, form, status)

    name = name.strip()
    number = normalise_phone(phone)
    files = [p for p in photos or [] if p.filename]
    if not name:
        return fail("Enter the mother's name.")
    if number is None:
        return fail("Enter a 10-digit mobile number, e.g. 98450 12345.")
    if channel not in CHANNELS:
        return fail("Choose where to send her messages.")
    if not files:
        return fail("Add at least one photo of the discharge papers.")
    if len(files) > _MAX_PHOTOS:
        return fail(f"At most {_MAX_PHOTOS} photos.")
    try:
        images = [await _read_photo(f) for f in files]
        plan_id = register_discharge(session, name, number, images, channel)
    except HTTPException as exc:
        return fail(str(exc.detail), exc.status_code)
    except RegistrationError as exc:
        return fail(str(exc), exc.status)

    background_tasks.add_task(start_reading, plan_id)  # one Gemini vision call
    return RedirectResponse(f"/dashboard/plans/{plan_id}", status_code=303)


@router.post("/discharge/sample")
def create_sample_discharge(
    request: Request,
    background_tasks: BackgroundTasks,
    name: str = Form(""),
    phone: str = Form(""),
    channel: str = Form("simulator"),
    session: Session = Depends(get_session),
) -> Response:
    """The synthetic papers, optionally for another name/number (e.g. your own phone on WhatsApp)."""
    form = {"sample_name": name, "sample_phone": phone, "sample_channel": channel}
    name = name.strip() or SAMPLE_MOTHER[0]
    number = normalise_phone(phone) if phone.strip() else SAMPLE_MOTHER[1]
    if number is None:
        return _new_form(request, "Enter a 10-digit mobile number, e.g. 98450 12345.", form, 400)
    if channel not in CHANNELS:
        return _new_form(request, "Choose where to send her messages.", form, 400)
    images = [((SAMPLE_DIR / f).read_bytes(), ".jpg") for f in SAMPLE_FILES]
    try:
        plan_id = register_discharge(session, name, number, images, channel)
    except RegistrationError as exc:
        return _new_form(request, f"{exc} To run the sample again: python -m data.synthetic.seed --reset",
                         form, exc.status)  # fmt: skip
    background_tasks.add_task(start_reading, plan_id)
    return RedirectResponse(f"/dashboard/plans/{plan_id}", status_code=303)


@router.get("/sample/{filename}")
def sample_photo(filename: str) -> FileResponse:
    if filename not in SAMPLE_FILES:  # fixed list: no paths from the URL
        raise HTTPException(404)
    return FileResponse(SAMPLE_DIR / filename)


@router.get("/plans/{plan_id}", response_class=HTMLResponse)
def plan_page(request: Request, plan_id: int, session: Session = Depends(get_session)) -> HTMLResponse:
    plan, mother = _plan_or_404(session, plan_id)
    return templates.TemplateResponse(request, "dashboard/plan.html", _panel_context(plan, mother))


@router.get("/plans/{plan_id}/panel", response_class=HTMLResponse)
def plan_panel(request: Request, plan_id: int, session: Session = Depends(get_session)) -> HTMLResponse:
    plan, mother = _plan_or_404(session, plan_id)
    return _panel(request, plan, mother)


@router.get("/plans/{plan_id}/photos/{index}")
def plan_photo(plan_id: int, index: int, session: Session = Depends(get_session)) -> FileResponse:
    plan, _ = _plan_or_404(session, plan_id)
    if not 0 <= index < len(plan.source_photos):
        raise HTTPException(404, "Photo deleted or not found")
    path = Path(plan.source_photos[index])
    if not path.is_file():
        raise HTTPException(404, "Photo deleted or not found")
    return FileResponse(path, headers={"Cache-Control": "no-store"})


@router.post("/plans/{plan_id}/retry")
def retry(plan_id: int, background_tasks: BackgroundTasks, session: Session = Depends(get_session)) -> Response:
    plan, _ = _plan_or_404(session, plan_id)
    if plan_stage(plan) != "failed":
        raise HTTPException(409, "Only a failed reading can be retried.")
    plan.extraction = None  # back to "reading"
    session.add(plan)
    session.commit()
    background_tasks.add_task(start_reading, plan_id)
    return Response(status_code=204, headers={"HX-Redirect": f"/dashboard/plans/{plan_id}"})


@router.post("/plans/{plan_id}/approve", response_class=HTMLResponse)
async def approve(request: Request, plan_id: int, session: Session = Depends(get_session)) -> Response:
    plan, mother = _plan_or_404(session, plan_id)
    if plan_stage(plan) != "review":
        raise HTTPException(409, "This plan is not waiting for review.")
    form = await request.form()
    fields = {key: [str(v) for v in form.getlist(key)] for key in form.keys()}
    draft, renumbered = form_to_draft(fields)
    verified_by = (form.get("verified_by") or "").strip()
    uncertain = _renumber((plan.extraction or {}).get("uncertain", {}), renumbered)

    errors: dict[str, str] = {}
    if not verified_by:
        errors["verified_by"] = "Enter your name and role."
    if form.get("confirm") != "yes":
        errors["confirm"] = "Tick the box to confirm you checked the plan against the papers."
    try:
        final = PlanDraft.model_validate(draft)
    except ValidationError as exc:
        errors.update(errors_by_field(exc))
    if errors:
        return _panel(request, plan, mother, draft=draft, uncertain=uncertain, errors=errors,
                      verified_by=verified_by)  # fmt: skip

    decide(plan_id, {"action": "approve", "plan": final.model_dump(mode="json"), "verified_by": verified_by})
    return Response(status_code=204, headers={"HX-Redirect": f"/dashboard/plans/{plan_id}"})


@router.post("/plans/{plan_id}/reject")
def reject(
    plan_id: int,
    verified_by: str = Form(""),
    reason: str = Form(""),
    session: Session = Depends(get_session),
) -> Response:
    plan, _ = _plan_or_404(session, plan_id)
    if plan_stage(plan) not in ("review", "failed"):
        raise HTTPException(409, "This plan is not waiting for review.")
    if plan_stage(plan) == "failed":
        # The graph ended after the failed read; nothing to resume. Call the node directly.
        reject_node({"plan_id": plan_id, "decision": {"verified_by": verified_by, "reason": reason}}, {})
    else:
        decide(plan_id, {"action": "reject", "verified_by": verified_by, "reason": reason})
    return Response(status_code=204, headers={"HX-Redirect": f"/dashboard/plans/{plan_id}"})


@router.post("/plans/{plan_id}/consent")
def resend_consent(plan_id: int, session: Session = Depends(get_session)) -> Response:
    """Send the consent message again, e.g. after she messaged the WhatsApp number
    (24-hour window), or after STOP when she wants to restart (fresh consent)."""
    plan, mother = _plan_or_404(session, plan_id)
    if plan.status != PlanStatus.verified:
        raise HTTPException(409, "Only a verified plan can be sent.")
    if mother.status not in (MotherStatus.pending, MotherStatus.stopped):
        raise HTTPException(409, f"{mother.name} is already {MotherStatus(mother.status).value}.")
    send_consent(plan_id)
    return Response(status_code=204, headers={"HX-Redirect": f"/dashboard/plans/{plan_id}"})


@router.post("/scheduler/run", response_class=HTMLResponse)
def run_scheduler(request: Request, at: str = Form(""), session: Session = Depends(get_session)) -> HTMLResponse:
    """Demo: send whatever reminders / check-ins would go out at HH:MM today. The same
    rules apply (daily limit, each slot once, 24-hour window)."""
    try:
        when = time.fromisoformat(at)
    except ValueError:
        raise HTTPException(400, "Use HH:MM, e.g. 08:00") from None
    now = datetime.combine(today_local(), when, ZoneInfo(get_settings().timezone))
    return _home(request, session, scheduler.tick(now), at)


# ---------------------------------------------------------------- mothers and alerts


def _mother_or_404(session: Session, mother_id: int) -> Mother:
    mother = session.get(Mother, mother_id)
    if mother is None:
        raise HTTPException(404, "Mother not found")
    return mother


def _reports_made(session: Session, mother_id: int) -> list[dict[str, Any]]:
    """Her reports, newest first, from the audit log (which never holds their contents)."""
    from app.reports.report import CATEGORIES

    entries = session.exec(
        select(AuditLog).where(AuditLog.mother_id == mother_id, AuditLog.action == "report.generated")
        .order_by(col(AuditLog.id).desc()).limit(20)
    ).all()  # fmt: skip
    rows = []
    for entry in entries:
        detail = entry.detail or {}
        file = str(detail.get("file", ""))
        rows.append({
            "at": entry.created_at,
            "by": entry.actor,
            "purpose": detail.get("purpose", ""),
            "shows": [CATEGORIES[c][0] for c in detail.get("categories", []) if c in CATEGORIES],
            "file": file if file and (get_settings().reports_dir / file).is_file() else None,
        })
    return rows


@router.get("/mothers/{mother_id}", response_class=HTMLResponse)
def mother_page(mother_id: int, request: Request, session: Session = Depends(get_session)) -> HTMLResponse:
    mother = _mother_or_404(session, mother_id)
    plan = session.exec(
        select(CarePlan).where(CarePlan.mother_id == mother_id)
        .order_by(col(CarePlan.created_at).desc(), col(CarePlan.id).desc())
    ).first()  # fmt: skip
    return templates.TemplateResponse(
        request, "dashboard/mother.html",
        {"mother": mother, "plan": plan, "stage": plan_stage(plan) if plan else None,
         "open_alerts": needs_attention(session, mother_id), "resolved": recently_resolved(session, mother_id, 10),
         "reports": _reports_made(session, mother_id), "resolutions": RESOLUTIONS,
         "verified": plan is not None and plan.status == PlanStatus.verified,
         "contact": request.query_params.get("contact")},
    )  # fmt: skip


@router.get("/mothers/{mother_id}/report/view", response_class=HTMLResponse)
def view_report(mother_id: int, session: Session = Depends(get_session)) -> HTMLResponse:
    """Her full report as a page (the same template as the PDF), embedded on her dashboard
    page. Only with a verified plan. Audited, never its contents."""
    from app.reports.report import CATEGORIES, render_html, report_data
    from app.web.reports import PRIVATE_HEADERS

    _mother_or_404(session, mother_id)
    plan = session.exec(
        select(CarePlan).where(CarePlan.mother_id == mother_id, CarePlan.status == PlanStatus.verified)
    ).first()
    if plan is None:
        raise HTTPException(404, "No verified care plan yet")
    html = render_html(report_data(session, mother_id, list(CATEGORIES)))
    html = html.replace("</head>", "<style>@media screen { body { background: transparent; padding: 0; } "
                        ".page { border-radius: 0; } }</style></head>", 1)  # fmt: skip
    audit(session, actor="health_worker", action="report.viewed", mother_id=mother_id, detail={})
    session.commit()
    return HTMLResponse(html, headers=PRIVATE_HEADERS)


@router.post("/mothers/{mother_id}/report")
def make_report(mother_id: int, session: Session = Depends(get_session)) -> RedirectResponse:
    """Her full report for the health worker (every category). Audited."""
    from app.reports.report import CATEGORIES, write_report

    _mother_or_404(session, mother_id)
    path = write_report(session, mother_id, list(CATEGORIES), actor="health_worker", purpose="dashboard")
    session.commit()
    return RedirectResponse(f"/reports/{path.name}", status_code=303)


def _back(next_page: str, **query: str) -> str:
    """Where to go after an alert action: only our own dashboard pages, never off-site."""
    back = next_page if next_page.startswith("/dashboard") and not next_page.startswith("//") else "/dashboard"
    if query:
        path, _, fragment = back.partition("#")
        path += ("&" if "?" in path else "?") + "&".join(f"{k}={v}" for k, v in query.items())
        back = path + (f"#{fragment}" if fragment else "")
    return back


@router.post("/alerts/{alert_id}/message")
def message_about_alert(
    alert_id: int,
    text: str = Form(""),
    sender: str = Form(""),
    next_page: str = Form("/dashboard"),
    session: Session = Depends(get_session),
) -> RedirectResponse:
    """A health worker writes to her about an alert, on her own channel (simulator or WhatsApp).

    A person's message, not Aaroh's: it does not count toward the daily limit, and the
    alert becomes "acknowledged" with who wrote and when. WhatsApp allows it only within
    24 hours of her last message. Audited without the text."""
    alert = session.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(404)
    mother = _mother_or_404(session, alert.mother_id)
    text, sender = text.strip()[:MAX_HEALTH_WORKER_TEXT], " ".join(sender.split())[:80]
    if not text:
        return RedirectResponse(_back(next_page, contact="empty"), status_code=303)
    body = f"{text}\n\n– {sender}" if sender else text
    try:
        get_channel(mother.channel).send(
            OutgoingMessage(phone=mother.phone, mother_id=mother.id, text=body, kind=MessageKind.health_worker)
        )
        result = "sent"
    except OutsideWindowError:
        result = "outside_window"
    except Exception:
        log.exception("health worker message not sent")
        result = "failed"
    if result == "sent":
        alert.contacted_at, alert.contacted_by = utcnow(), sender or "health worker"
        if alert.status == AlertStatus.open:
            alert.status = AlertStatus.acknowledged
        session.add(alert)
    audit(session, actor="health_worker", action="alert.contacted", mother_id=mother.id,
          detail={"alert": alert.id, "by": sender or None, "channel": mother.channel, "result": result})  # fmt: skip
    session.commit()
    return RedirectResponse(_back(next_page, contact=result), status_code=303)


@router.post("/alerts/{alert_id}/{action}")
def update_alert(
    alert_id: int,
    action: str,
    next_page: str = Form("/dashboard"),
    resolution: str = Form(""),
    session: Session = Depends(get_session),
) -> RedirectResponse:
    new_status = {"acknowledge": AlertStatus.acknowledged, "resolve": AlertStatus.resolved}.get(action)
    alert = session.get(Alert, alert_id)
    if new_status is None or alert is None:
        raise HTTPException(404)
    alert.status = new_status
    if new_status == AlertStatus.resolved:
        alert.resolved_at = utcnow()
        alert.resolution = resolution if resolution in RESOLUTIONS else None
    session.add(alert)
    audit(session, actor="health_worker", action=f"alert.{new_status.value}", mother_id=alert.mother_id,
          detail={"alert": alert.id, "level": AlertLevel(alert.level).value, "resolution": alert.resolution})  # fmt: skip
    session.commit()
    return RedirectResponse(_back(next_page), status_code=303)
