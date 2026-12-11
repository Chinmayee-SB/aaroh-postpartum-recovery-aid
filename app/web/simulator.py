"""Built-in chat simulator: a WhatsApp-style page that uses the same core as Twilio.

POST /simulator/send acknowledges at once and runs `handle_incoming` as a
background task (the same pattern as the Twilio webhook). The thread partial is
polled by HTMX, so replies appear when `SimulatorChannel.send()` saves them.
"""

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, col, select

from app.agent.graph import handle_incoming
from app.channels.base import IncomingMessage
from app.config import get_settings
from app.db import get_session
from app.models import DoctorQuestion, Message, Mother, Observation

router = APIRouter(prefix="/simulator", tags=["simulator"])

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

_AUDIO_SUFFIXES = {".ogg", ".opus", ".oga", ".wav", ".mp3", ".m4a", ".aac", ".webm", ".amr"}
_MAX_AUDIO_BYTES = 16 * 1024 * 1024  # WhatsApp's own media limit


def _ist(dt: datetime) -> str:
    """UTC timestamp -> '10 Dec, 14:05' in the configured timezone (IST)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(ZoneInfo(get_settings().timezone)).strftime("%d %b, %H:%M")


templates.env.filters["ist"] = _ist


def _mother_or_404(session: Session, phone: str | None) -> Mother:
    query = select(Mother).order_by(col(Mother.id))
    if phone:
        query = query.where(Mother.phone == phone)
    mother = session.exec(query).first()
    if mother is None:
        raise HTTPException(404, "No mother found. Run: python -m data.synthetic.seed")
    return mother


@router.get("", response_class=HTMLResponse)
def simulator_page(
    request: Request, phone: str | None = None, session: Session = Depends(get_session)
) -> HTMLResponse:
    mother = _mother_or_404(session, phone)
    mothers = session.exec(select(Mother).order_by(col(Mother.id))).all()
    return templates.TemplateResponse(
        request, "simulator.html", {"mother": mother, "mothers": mothers}
    )


@router.get("/thread", response_class=HTMLResponse)
def thread(request: Request, phone: str, session: Session = Depends(get_session)) -> HTMLResponse:
    mother = _mother_or_404(session, phone)
    messages = session.exec(
        select(Message)
        .where(Message.phone == mother.phone)
        .order_by(col(Message.created_at), col(Message.id))
    ).all()
    return templates.TemplateResponse(
        request, "_thread.html", {"mother": mother, "messages": messages}
    )


@router.post("/send")
async def send(
    background_tasks: BackgroundTasks,
    phone: str = Form(...),
    text: str = Form(""),
    audio: UploadFile | None = None,
) -> Response:
    text = text.strip()
    has_audio = audio is not None and bool(audio.filename)
    if not text and not has_audio:
        raise HTTPException(400, "Type a message or choose an audio file.")

    media_path: Path | None = None
    media_type: str | None = None
    if has_audio:
        assert audio is not None
        media_path, media_type = await _save_audio(audio)

    incoming = IncomingMessage(
        channel="simulator",
        phone=phone,
        text=text or None,
        media_path=media_path,
        media_type=media_type,
    )
    # Acknowledge now; the reply goes out through Channel.send() in the background.
    background_tasks.add_task(handle_incoming, incoming)
    return Response(status_code=202, headers={"HX-Trigger": "thread-refresh"})


async def _save_audio(audio: UploadFile) -> tuple[Path, str]:
    content_type = audio.content_type or ""
    suffix = Path(audio.filename or "").suffix.lower()
    if not content_type.startswith("audio/") and suffix not in _AUDIO_SUFFIXES:
        raise HTTPException(415, "Please upload an audio file.")

    uploads = get_settings().uploads_dir
    uploads.mkdir(parents=True, exist_ok=True)
    # Random name; never trust the uploaded filename.
    path = uploads / f"{uuid4().hex}{suffix if suffix in _AUDIO_SUFFIXES else '.bin'}"

    size = 0
    with path.open("wb") as out:
        while chunk := await audio.read(1024 * 1024):
            size += len(chunk)
            if size > _MAX_AUDIO_BYTES:
                out.close()
                path.unlink(missing_ok=True)
                raise HTTPException(413, "Audio file is too large (16 MB max).")
            out.write(chunk)
    return path, content_type or "audio/unknown"


# ---------------------------------------------------------------- timeline

timeline_router = APIRouter(tags=["timeline"])


@timeline_router.get("/timeline", response_class=HTMLResponse)
def timeline_page(
    request: Request, phone: str | None = None, session: Session = Depends(get_session)
) -> HTMLResponse:
    mother = _mother_or_404(session, phone)
    observations = session.exec(
        select(Observation)
        .where(Observation.mother_id == mother.id)
        .order_by(col(Observation.created_at).desc(), col(Observation.id).desc())
    ).all()
    questions = session.exec(
        select(DoctorQuestion)
        .where(DoctorQuestion.mother_id == mother.id)
        .order_by(col(DoctorQuestion.created_at).desc())
    ).all()
    message_ids = {o.message_id for o in observations if o.message_id is not None}
    voice_ids = set(
        session.exec(
            select(Message.id).where(
                col(Message.id).in_(message_ids), col(Message.media_type).is_not(None)
            )
        ).all()
    )
    return templates.TemplateResponse(
        request,
        "timeline.html",
        {
            "mother": mother,
            "observations": observations,
            "questions": questions,
            "voice_ids": voice_ids,
        },
    )
