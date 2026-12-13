"""Discharge papers -> draft care plan for a health worker to verify.

1. `read_papers(photos)`: one Gemini vision call (temperature 0) returns a
   `PapersReading`: what is WRITTEN on the papers, nothing inferred.
2. `build_draft(reading, ...)`: plain code turns it into an editable `PlanDraft`:
   "1-0-1" -> 08:00 and 20:00, "x 3 months" -> an end date, "after 1 week" -> a date.
   Anything doubtful goes into `uncertain`, a {field key: reason} map the
   verification screen highlights.
3. The health worker edits and approves. `PlanDraft` validates the final form,
   and only then does anything reach the mother.

Field keys are dotted paths ("medications.1.end_date"), shared by the
uncertain map, form input names and validation errors.
"""

import base64
import io
import logging
import re
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

from langchain_core.messages import HumanMessage
from PIL import Image, ImageOps
from pydantic import BaseModel, Field, ValidationError, field_validator

from app.config import get_settings
from app.llm import LLMUnavailable, get_chat_model

log = logging.getLogger(__name__)

MAX_IMAGE_SIDE = 2000  # px; phone photos are shrunk before upload to Gemini
LOW_CONFIDENCE = 0.8
SLOT_TIMES = {"morning": "08:00", "afternoon": "14:00", "night": "20:00"}
UNIT_DAYS = {"days": 1, "weeks": 7, "months": 30}

# ---------------------------------------------------------------- what Gemini returns


class ReadDelivery(BaseModel):
    date: str | None = Field(None, description="Delivery date as YYYY-MM-DD")
    type: Literal["vaginal", "assisted", "c_section", "unknown"] = Field(
        description="vaginal = normal delivery (with or without episiotomy); "
        "assisted = forceps or vacuum; c_section = caesarean / LSCS"
    )
    type_text: str | None = Field(None, description="Delivery type exactly as written")
    indication: str | None = Field(None, description="Reason for C-section if written")
    admission_date: str | None = Field(None, description="YYYY-MM-DD")
    discharge_date: str | None = Field(None, description="YYYY-MM-DD")
    hospital: str | None = None
    baby: str | None = Field(None, description="Baby details as written, e.g. 'Live male, 3.1 kg'")
    baby_birth_weight_g: int | None = Field(None, description="Birth weight in grams")


class ReadMedication(BaseModel):
    name: str = Field(description="Medicine and strength, without Tab./Cap./Syp., e.g. 'Labetalol 100 mg'")
    form: str | None = Field(None, description="tablet, capsule, syrup, ...")
    dose: str = Field(description="Amount per dose, e.g. '1 tablet'. Use '1 tablet'/'1 capsule' if not written")
    pattern: str | None = Field(
        None,
        description="Morning-afternoon-night pattern exactly as written, e.g. '1-0-1', '0-0-1'. "
        "null if not written as a pattern",
    )
    frequency_text: str = Field(description="How often, exactly as written: '1-0-1', 'BD', 'SOS for pain', ...")
    as_needed: bool = Field(description="true for SOS / PRN / 'when needed'")
    duration_value: int | None = Field(None, description="e.g. 3 for 'x 3 months'")
    duration_unit: Literal["days", "weeks", "months"] | None = None
    instructions: str | None = Field(None, description="e.g. 'after food', only if written")
    purpose: str | None = Field(None, description="Only if the papers say what it is for; never guess")
    confidence: float = Field(ge=0, le=1, description="How sure you are this line was read correctly")


class ReadAppointment(BaseModel):
    title: str = Field(description="e.g. 'Episiotomy wound check', '6-week postnatal check-up'")
    kind: Literal["stitch_check", "postnatal_6_week", "bp_check", "other"]
    date: str | None = Field(None, description="YYYY-MM-DD, only if a date is written")
    time: str | None = Field(None, description="HH:MM 24-hour, only if written")
    after_value: int | None = Field(None, description="For 'after 1 week': 1")
    after_unit: Literal["days", "weeks", "months"] | None = None
    location: str | None = None
    confidence: float = Field(ge=0, le=1)


class PapersReading(BaseModel):
    patient_name: str | None = None
    patient_age: int | None = None
    delivery: ReadDelivery
    risk_factors: list[str] = Field(default_factory=list, description="Conditions found in this pregnancy/delivery")
    instructions: list[str] = Field(default_factory=list, description="Advice on discharge, one item each")
    warning_signs: list[str] = Field(default_factory=list, description="'Return immediately if' signs, one each")
    medications: list[ReadMedication] = Field(default_factory=list)
    appointments: list[ReadAppointment] = Field(default_factory=list)
    unreadable: list[str] = Field(
        default_factory=list, description="Parts you could not read clearly, e.g. 'dose of medicine 3'"
    )


READ_PROMPT = """You are reading photos of an Indian hospital's postpartum discharge papers
(discharge summary and/or prescription) so a nurse can check them.

Rules:
- Copy only what is WRITTEN. Never add medicines, doses, dates or advice from general knowledge.
- Dates on Indian papers are DD/MM/YYYY or DD/MM/YY. Output them as YYYY-MM-DD.
- Medicines: one entry per prescribed medicine, in the order written. Keep the strength in the name.
  Patterns like 1-0-1 mean morning-afternoon-night; copy them exactly into "pattern".
  SOS / PRN / "if needed" means as_needed = true.
- "x 3 months", "for 5 days" -> duration_value and duration_unit.
- Follow-ups: if a date is written use it; for "after 1 week" fill after_value/after_unit and leave date null.
- Split advice and danger signs into short separate items, in plain words as written.
- If anything is hard to read (handwriting, blur, cut off), still give your best reading, lower its
  confidence, and describe it in "unreadable"."""


# ---------------------------------------------------------------- the editable draft

HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class _Form(BaseModel):
    """Form values arrive as strings: an empty box means "not set"."""

    @field_validator("*", mode="before")
    @classmethod
    def _blank_to_none(cls, value: Any) -> Any:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class DeliveryDraft(_Form):
    date: date
    type: Literal["vaginal", "assisted", "c_section"]
    type_text: str | None = None
    indication: str | None = None
    discharge_date: date
    hospital: str | None = None
    baby: str | None = None
    baby_birth_weight_g: int | None = Field(None, ge=300, le=7000)


class MedicationDraft(_Form):
    name: str = Field(min_length=2)
    dose: str = Field(min_length=1)
    purpose: str | None = None
    times: list[str] = Field(default_factory=list, description="IST HH:MM; empty = only when needed")
    instructions: str | None = None
    start_date: date | None = None
    end_date: date | None = None  # None = until the doctor says otherwise

    @field_validator("times", mode="before")
    @classmethod
    def _split_times(cls, value: Any) -> Any:
        if value is None:
            return []
        if isinstance(value, str):
            return [t.strip() for t in value.split(",") if t.strip()]
        return value

    @field_validator("times")
    @classmethod
    def _hhmm(cls, value: list[str]) -> list[str]:
        out = []
        for t in value:
            m = HHMM.match(t)
            if not m:
                raise ValueError(f"'{t}' is not a 24-hour time like 08:00")
            out.append(f"{int(m.group(1)):02d}:{m.group(2)}")
        return sorted(set(out))


class AppointmentDraft(_Form):
    title: str = Field(min_length=2)
    kind: str = "other"
    date: date
    time: str | None = None
    location: str | None = None
    notes: str | None = None

    @field_validator("time")
    @classmethod
    def _hhmm(cls, value: str | None) -> str | None:
        if value is None:
            return None
        m = HHMM.match(value.strip())
        if not m:
            raise ValueError(f"'{value}' is not a 24-hour time like 10:00")
        return f"{int(m.group(1)):02d}:{m.group(2)}"


class PlanDraft(BaseModel):
    """What the health worker approves. Validated again on approval."""

    mother_name: str = Field(min_length=1)
    delivery: DeliveryDraft
    risk_factors: list[str] = Field(default_factory=list)
    instructions: list[str] = Field(default_factory=list)
    warning_signs: list[str] = Field(default_factory=list)
    medications: list[MedicationDraft] = Field(default_factory=list)
    appointments: list[AppointmentDraft] = Field(default_factory=list)

    @field_validator("risk_factors", "instructions", "warning_signs", mode="before")
    @classmethod
    def _lines(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [line.strip(" -•\t") for line in value.splitlines() if line.strip(" -•\t")]
        return value


def errors_by_field(exc: ValidationError) -> dict[str, str]:
    """Pydantic errors -> {"medications.1.times": "message"} using the shared field keys."""
    out: dict[str, str] = {}
    for err in exc.errors():
        key = ".".join(str(part) for part in err["loc"])
        msg = err["msg"].removeprefix("Value error, ")
        if err["type"] == "missing" or err.get("input", "") is None:
            msg = "Required"
        out.setdefault(key, msg)
    return out


# ---------------------------------------------------------------- Gemini call


def _image_block(path: Path) -> dict[str, str]:
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
    return {"type": "image", "base64": base64.b64encode(buf.getvalue()).decode(), "mime_type": "image/jpeg"}


def _read_with(model_name: str, message: HumanMessage) -> PapersReading:
    try:
        llm = get_chat_model(temperature=0.0, timeout=120, model=model_name)
        result = llm.with_structured_output(PapersReading).invoke([message])
    except LLMUnavailable:
        raise
    except Exception as exc:
        raise LLMUnavailable(f"Reading the papers failed: {type(exc).__name__}: {exc}") from exc
    if not isinstance(result, PapersReading):
        raise LLMUnavailable("Gemini returned no structured reading")
    return result


def read_papers(photos: list[Path]) -> tuple[PapersReading, str]:
    """One Gemini vision call over all photos, with one fallback model if the main
    one fails. Returns the reading and the model that produced it.
    Raises LLMUnavailable if every model fails."""
    settings = get_settings()
    content: list[Any] = [{"type": "text", "text": READ_PROMPT}]
    content += [_image_block(p) for p in photos]
    message = HumanMessage(content=content)

    models = [settings.gemini_model]
    fallback = settings.gemini_papers_fallback_model
    if fallback and fallback != settings.gemini_model:
        models.append(fallback)

    last: LLMUnavailable | None = None
    for name in models:
        started = time.monotonic()
        try:
            result = _read_with(name, message)
        except LLMUnavailable as exc:
            if "GEMINI_API_KEY" in str(exc):
                raise  # no key: a fallback model cannot help
            log.warning("discharge: %s failed after %.1fs: %s", name, time.monotonic() - started, exc)
            last = exc
            continue
        log.info("discharge: %s read %d photo(s) in %.1fs, %d medicine(s), %d follow-up(s)",
                 name, len(photos), time.monotonic() - started,
                 len(result.medications), len(result.appointments))  # fmt: skip
        return result, name
    assert last is not None
    raise last


# ---------------------------------------------------------------- reading -> draft


def _parse_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _names_match(a: str, b: str) -> bool:
    def norm(s: str) -> str:
        return re.sub(r"\(.*?\)|[^a-z]", "", s.lower())

    return bool(norm(a)) and (norm(a) in norm(b) or norm(b) in norm(a))


_FREQUENCY_TIMES = {
    "od": ["08:00"], "once daily": ["08:00"], "bd": ["08:00", "20:00"], "bid": ["08:00", "20:00"],
    "twice daily": ["08:00", "20:00"], "tds": ["08:00", "14:00", "20:00"],
    "tid": ["08:00", "14:00", "20:00"], "hs": ["20:00"], "at night": ["20:00"],
}  # fmt: skip


def _med_times(med: ReadMedication) -> tuple[list[str], str | None]:
    """Times for a medicine, plus a reason if a nurse should double-check them."""
    if med.as_needed:
        return [], None
    pattern = (med.pattern or "").replace(" ", "")
    if re.fullmatch(r"[0-9½]-[0-9½]-[0-9½]", pattern):
        parts = pattern.split("-")
        times = [t for t, part in zip(SLOT_TIMES.values(), parts, strict=True) if part != "0"]
        if any(part not in "01" for part in parts):
            return times, f"pattern {pattern}: more than one tablet at a time? check the dose"
        return times, None
    key = med.frequency_text.strip().lower().rstrip(".")
    if key in _FREQUENCY_TIMES:
        return list(_FREQUENCY_TIMES[key]), f"times set from '{med.frequency_text}'; check the hours"
    return [], f"could not turn '{med.frequency_text}' into times"


def build_draft(
    reading: PapersReading, *, registered_name: str, today: date
) -> tuple[dict[str, Any], dict[str, str]]:
    """PapersReading -> (draft as form-ready JSON, {field key: reason to check})."""
    uncertain: dict[str, str] = {}

    def flag(key: str, reason: str) -> None:
        uncertain.setdefault(key, reason)

    d = reading.delivery
    delivery_date = _parse_date(d.date)
    discharge_date = _parse_date(d.discharge_date)
    if delivery_date is None:
        flag("delivery.date", "not found on the papers")
    if discharge_date is None:
        flag("delivery.discharge_date", "not found; medicine dates count from today")
    if d.type == "unknown":
        flag("delivery.type", "delivery type not clear")
    if not d.hospital:
        flag("delivery.hospital", "hospital not found on the papers")
    if delivery_date and discharge_date and discharge_date < delivery_date:
        flag("delivery.discharge_date", "discharge is before delivery")
    if delivery_date and delivery_date > today:
        flag("delivery.date", "date is in the future")

    if reading.patient_name and not _names_match(reading.patient_name, registered_name):
        flag("mother_name", f"papers say '{reading.patient_name}': are these her papers?")

    course_start = discharge_date or today
    medications: list[dict[str, Any]] = []
    for i, med in enumerate(reading.medications):
        times, why = _med_times(med)
        if why:
            flag(f"medications.{i}.times", why)
        end: date | None = None
        if med.duration_value and med.duration_unit:
            end = course_start + timedelta(days=med.duration_value * UNIT_DAYS[med.duration_unit] - 1)
            if med.duration_unit == "months":
                flag(f"medications.{i}.end_date", f"{med.duration_value} month(s) counted as "
                     f"{med.duration_value * 30} days")  # fmt: skip
        elif not med.as_needed:
            flag(f"medications.{i}.end_date", "no duration written; empty means until the doctor stops it")
        if med.confidence < LOW_CONFIDENCE:
            flag(f"medications.{i}.name", f"hard to read (confidence {med.confidence:.0%})")
        instructions = med.instructions
        if med.as_needed:
            instructions = "; ".join(x for x in (med.frequency_text, instructions) if x)
        medications.append({
            "name": med.name, "dose": med.dose, "purpose": med.purpose, "times": times,
            "instructions": instructions, "start_date": course_start.isoformat(),
            "end_date": end.isoformat() if end else None,
        })  # fmt: skip

    appointments: list[dict[str, Any]] = []
    for i, appt in enumerate(reading.appointments):
        when = _parse_date(appt.date)
        if when is None and appt.after_value and appt.after_unit:
            base = discharge_date or today
            when = base + timedelta(days=appt.after_value * UNIT_DAYS[appt.after_unit])
            unit = appt.after_unit.removesuffix("s") if appt.after_value == 1 else appt.after_unit
            flag(f"appointments.{i}.date", f"'after {appt.after_value} {unit}' counted from "
                 f"{'discharge' if discharge_date else 'today'}; confirm the day")  # fmt: skip
        elif when is None:
            flag(f"appointments.{i}.date", "no date found")
        elif discharge_date and when < discharge_date:
            flag(f"appointments.{i}.date", "before the discharge date")
        if appt.confidence < LOW_CONFIDENCE:
            flag(f"appointments.{i}.title", f"hard to read (confidence {appt.confidence:.0%})")
        appointments.append({
            "title": appt.title, "kind": appt.kind, "date": when.isoformat() if when else None,
            "time": appt.time, "location": appt.location, "notes": None,
        })  # fmt: skip

    if not medications:
        flag("medications", "no medicines found; check the prescription photo")
    for note in reading.unreadable:
        flag(f"unreadable.{len(uncertain)}", note)

    draft = {
        "mother_name": registered_name,
        "delivery": {
            "date": delivery_date.isoformat() if delivery_date else None,
            "type": d.type if d.type != "unknown" else None,
            "type_text": d.type_text, "indication": d.indication,
            "discharge_date": discharge_date.isoformat() if discharge_date else None,
            "hospital": d.hospital, "baby": d.baby, "baby_birth_weight_g": d.baby_birth_weight_g,
        },  # fmt: skip
        "risk_factors": reading.risk_factors,
        "instructions": reading.instructions,
        "warning_signs": reading.warning_signs,
        "medications": medications,
        "appointments": appointments,
    }
    return draft, uncertain
