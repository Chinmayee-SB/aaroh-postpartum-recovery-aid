"""Shared by the web pages: one Jinja2 environment and the IST time filter."""

from datetime import UTC, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.templating import Jinja2Templates

from app.config import get_settings

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


def _local(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(ZoneInfo(get_settings().timezone))


def ist(dt: datetime) -> str:
    """UTC timestamp -> '10 Dec, 14:05' in the configured timezone (IST)."""
    return _local(dt).strftime("%d %b, %H:%M")


def ist_time(dt: datetime) -> str:
    """UTC timestamp -> '14:05' (IST): the time on a chat bubble."""
    return _local(dt).strftime("%H:%M")


def ist_day(dt: datetime) -> str:
    """UTC timestamp -> 'Today', 'Yesterday' or '10 Dec 2026' (IST): the chat's day dividers."""
    day = _local(dt).date()
    today = datetime.now(ZoneInfo(get_settings().timezone)).date()
    if day == today:
        return "Today"
    if (today - day).days == 1:
        return "Yesterday"
    return day.strftime("%d %b %Y")


def clock(t: time | None) -> str:
    """time(20, 0) -> '8:00 PM' (her reminder times, as she chose them)."""
    if t is None:
        return "—"
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def phone(number: str | None) -> str:
    """+919845012345 -> +91 98450 12345 (Indian mobiles); anything else unchanged."""
    if number and number.startswith("+91") and len(number) == 13 and number[1:].isdigit():
        return f"+91 {number[3:8]} {number[8:]}"
    return number or ""


templates.env.filters["ist"] = ist
templates.env.filters["phone"] = phone
templates.env.filters["clock"] = clock
templates.env.filters["ist_time"] = ist_time
templates.env.filters["ist_day"] = ist_day
