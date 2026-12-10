"""One helper for writing to audit_log (commands now; tool calls, views and shares later)."""

from typing import Any

from sqlmodel import Session

from app.models import AuditLog


def audit(
    session: Session,
    *,
    actor: str,
    action: str,
    mother_id: int | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditLog:
    """Add an audit row to the session. The caller commits."""
    row = AuditLog(mother_id=mother_id, actor=actor, action=action, detail=detail or {})
    session.add(row)
    return row
