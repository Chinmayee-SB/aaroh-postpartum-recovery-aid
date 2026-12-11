"""Observation extraction: her words -> structured observations.

Gemini only DESCRIBES what she said ({symptom, subject, negated, severity,
confidence, quote}). It never decides an alert level; fixed rules in
app/safety/ do that (Phase 5). Code, not the agent, saves these to her timeline.
"""

import logging
from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.llm import LLMUnavailable, get_chat_model
from app.models import Observation, Subject

log = logging.getLogger(__name__)


class ExtractedObservation(BaseModel):
    symptom: str = Field(
        description="Short English label, e.g. 'stitch pain', 'fever', 'heavy bleeding', "
        "'low mood', 'poor sleep', 'baby not feeding'."
    )
    subject: Literal["mother", "baby", "unclear"] = Field(
        description="Who it is about. 'unclear' if her words do not say."
    )
    negated: bool = Field(description="True if she says she does NOT have it ('jvara illa').")
    severity: Literal["mild", "moderate", "severe", "unknown"] = Field(
        description="How SHE describes it. 'unknown' if she gives no sense of degree."
    )
    confidence: float = Field(ge=0.0, le=1.0, description="How sure you are of this reading.")
    quote: str = Field(description="Her exact words this observation comes from.")


class ExtractionResult(BaseModel):
    observations: list[ExtractedObservation] = Field(default_factory=list)


EXTRACTION_PROMPT = """\
You read messages from a new mother in Karnataka, India, in the weeks after giving birth.
Messages may be in Kannada script, Kannada typed in English letters, English, or a mix.

List every health observation in the message: body symptoms, pain, bleeding, wound or
stitches, fever, breathing, mood, sleep, feeding, and anything about the baby's health.

Rules:
- Only what she actually says. Never add, guess or diagnose.
- A question with no symptom ("which tablet at night?") has no observations.
- Negation: "no fever", "jvara illa", "illa" after a symptom -> negated = true.
- Subject: the messages come from the mother. Use "mother" when she speaks about herself
  ("I", "my") or about something only she can have after birth (stitches, wound, vaginal
  bleeding, breasts, milk supply, her mood). Use "baby" when she names the baby
  ("magu", "maguvige", "baby"). Use "unclear" only when it could be either.
- Severity is how she describes it, not how serious you think it is.
- quote must be copied exactly from her message.
- Return an empty list if there is nothing health-related.
"""


def extract_observations(
    text: str, model: BaseChatModel | None = None
) -> list[ExtractedObservation]:
    """Raises LLMUnavailable if Gemini fails (the caller decides the fallback)."""
    if not text.strip():
        return []
    llm = model or get_chat_model(temperature=0.0)
    structured = llm.with_structured_output(ExtractionResult)
    try:
        result = structured.invoke(
            [SystemMessage(EXTRACTION_PROMPT), HumanMessage(text)]
        )
    except Exception as exc:  # network, quota, malformed output
        log.warning("Extraction failed: %s", type(exc).__name__)
        raise LLMUnavailable("Observation extraction failed") from exc
    if isinstance(result, dict):  # some fakes / versions return dicts
        result = ExtractionResult.model_validate(result)
    assert isinstance(result, ExtractionResult)
    return result.observations


def save_observations(
    session: Session,
    *,
    mother_id: int,
    observations: list[ExtractedObservation],
    message_id: int | None = None,
    source: str = "extraction",
) -> list[Observation]:
    """Add observations to her timeline. The caller commits."""
    rows = [
        Observation(
            mother_id=mother_id,
            message_id=message_id,
            symptom=o.symptom,
            subject=Subject(o.subject),
            negated=o.negated,
            severity=o.severity,
            confidence=o.confidence,
            quote=o.quote,
            source=source,
        )
        for o in observations
    ]
    session.add_all(rows)
    return rows
