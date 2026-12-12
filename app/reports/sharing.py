"""SHARE: she chooses which parts of her report her doctor sees.

SHARE (command, or the agent's manage_sharing tool) asks her to pick parts by
number. Her answer is read by code (`handle_share_answer`); picking IS the
confirmation. She then gets a PDF with only those parts, and forwards it to her
doctor herself. Nothing is sent to anyone else, and an unpicked part is never
read from the database.
"""

import logging
import re

from sqlmodel import Session, col, select

from app.agent import replies
from app.models import Consent, Mother
from app.reports.report import CATEGORIES, DOCTOR_COPY, write_report

log = logging.getLogger(__name__)

CHOICES = dict(enumerate(CATEGORIES, start=1))  # 1 -> "medications", ...
_STRIP = " \t\r\n.!?;:\"'"
_KN_DIGITS = str.maketrans("೦೧೨೩೪೫೬೭೮೯", "0123456789")
ALL = {"all", "everything", "ellaa", "ella", "ಎಲ್ಲಾ", "ಎಲ್ಲವೂ"}
NO = {"no", "n", "cancel", "illa", "beda", "ಇಲ್ಲ", "ಬೇಡ"}


def parse_choice(text: str | None) -> list[str] | None:
    """'1 2 4' / '1,4' / '೧ ೪' / 'all' -> categories; 'no' -> []; None if not an answer."""
    answer = (text or "").strip(_STRIP).lower().translate(_KN_DIGITS)
    if answer in ALL:
        return list(CATEGORIES)
    if answer in NO:
        return []
    if answer and re.fullmatch(r"[1-5][\s,1-5]*", answer):
        picked = {CHOICES[int(d)] for d in re.findall(r"[1-5]", answer)}
        return [c for c in CATEGORIES if c in picked]
    return None


def start_share(session: Session, mother: Mother) -> str:
    """Ask her what to share. Caller commits."""
    mother.pending_action = "share"
    session.add(mother)
    return replies.SHARE_CHOOSE


def _record_choice(session: Session, mother_id: int, chosen: list[str]) -> None:
    consent = session.exec(
        select(Consent).where(Consent.mother_id == mother_id, col(Consent.revoked_at).is_(None))
        .order_by(col(Consent.given_at).desc())
    ).first()  # fmt: skip
    if consent is not None:
        consent.share_with_doctor, consent.shared_categories = True, chosen
        session.add(consent)


def handle_share_answer(session: Session, mother: Mother, text: str | None) -> replies.Reply | None:
    """Her answer to SHARE -> the PDF with only her picked parts. None if it is not
    an answer (the question stays open). Caller commits."""
    assert mother.id is not None
    chosen = parse_choice(text)
    if chosen is None:
        return None
    mother.pending_action = None
    session.add(mother)
    if not chosen:
        return replies.Reply(replies.SHARE_CANCELLED)
    try:
        path = write_report(session, mother.id, chosen, actor="mother", purpose=DOCTOR_COPY)
    except Exception:
        log.exception("SHARE: could not build the PDF")
        return replies.Reply(replies.REPORT_FAILED)
    _record_choice(session, mother.id, chosen)
    names = [CATEGORIES[c] for c in chosen]
    return replies.Reply(replies.share_ready([kn for _, kn in names], [en for en, _ in names]), path)
