"""Shared by the web pages: one Jinja2 environment and the IST time filter."""

from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.templating import Jinja2Templates

from app.config import get_settings

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


def ist(dt: datetime) -> str:
    """UTC timestamp -> '10 Dec, 14:05' in the configured timezone (IST)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(ZoneInfo(get_settings().timezone)).strftime("%d %b, %H:%M")


templates.env.filters["ist"] = ist
