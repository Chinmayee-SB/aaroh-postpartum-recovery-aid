"""Small shared helpers for 'now' in her timezone and her place in recovery."""

import re
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.models import Mother


def now_local() -> datetime:
    return datetime.now(ZoneInfo(get_settings().timezone))


def today_local() -> date:
    return now_local().date()


def days_since_delivery(mother: Mother, today: date | None = None) -> int | None:
    if mother.delivery_date is None:
        return None
    return ((today or today_local()) - mother.delivery_date).days


def time_slot(hhmm: str) -> str:
    """'08:00' -> 'morning', '14:00' -> 'afternoon', '20:00' -> 'night'."""
    t = time.fromisoformat(hhmm)
    if time(5, 0) <= t < time(12, 0):
        return "morning"
    if time(12, 0) <= t < time(17, 0):
        return "afternoon"
    return "night"


def spoken_name(name: str) -> str:
    """The name we greet her by: "Shwetha (synthetic)" -> "Shwetha". Records keep the full name."""
    return re.sub(r"\s*\([^)]*\)", "", name).strip() or name
