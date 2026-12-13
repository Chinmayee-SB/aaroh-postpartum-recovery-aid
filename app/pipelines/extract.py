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
from app.safety.redflags import rulebook, symptom_codes

SymptomCode = Literal[symptom_codes()]  # type: ignore[valid-type]  (from rules.yaml)

log = logging.getLogger(__name__)


class ExtractedObservation(BaseModel):
    symptom: str = Field(
        description="Short English label, e.g. 'stitch pain', 'fever', 'heavy bleeding', "
        "'low mood', 'poor sleep', 'baby not feeding'."
    )
    code: SymptomCode = Field(  # type: ignore[valid-type]
        default="other",
        description="The closest symptom code from the list in the instructions; 'other' if none fits.",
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
- Only problems. Do not list what she says is fine or going well ("feeding well",
  "sleeping well", "I am fine"): those are not observations.
- Negation: "no fever", "jvara illa", "illa" after a symptom -> negated = true.
- Subject: the messages come from the mother. Use "mother" when she speaks about herself
  ("I", "my") or about something only she can have after birth (stitches, wound, vaginal
  bleeding, breasts, milk supply, her mood). Use "baby" when she names the baby
  ("magu", "maguvige", "baby") as having the problem. Normal baby behaviour given only as the
  reason for her own problem ("baby wakes at night, so I cannot sleep") is one observation
  about the mother (poor sleep), not about the baby. Use "unclear" only when it could be either.
- Feeling alone counts as low mood: "no one helps me", "yaaru help maadtilla", "no one
  listens", "I am alone". If she is also tired, list both: tiredness AND low_mood.
- Severity is how she describes it, not how serious you think it is.
  "a lot", "tumba", "jaasti", "very" -> severe; "a little", "swalpa" -> mild.
- quote must be copied exactly from her message.
- code: pick the closest code below. Use "heavy_bleeding" only when she says the bleeding
  is a lot / heavy / soaking pads / big clots; plain bleeding is "bleeding".
- Return an empty list if there is nothing health-related.

Symptom codes:
{codes}
"""


def _prompt(context: str | None) -> str:
    codes = "\n".join(f"- {code}: {info['hint']}" for code, info in rulebook().codes.items())
    prompt = EXTRACTION_PROMPT.replace("{codes}", codes)
    if context:
        prompt += (
            f"\nWe just asked her: \"{context}\"\nHer message may be an answer to that question: "
            "read 'yes' / 'haudu' / 'illa' as answers to it, and copy the question's topic into the observation.\n"
        )
    return prompt


def extract_observations(
    text: str, model: BaseChatModel | None = None, context: str | None = None
) -> list[ExtractedObservation]:
    """Raises LLMUnavailable if Gemini fails (the caller decides the fallback).

    `context`: a clarifying question we just asked, so "yes, a lot" can be read."""
    if not text.strip():
        return []
    llm = model or get_chat_model(temperature=0.0)
    structured = llm.with_structured_output(ExtractionResult)
    try:
        result = structured.invoke([SystemMessage(_prompt(context)), HumanMessage(text)])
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
            code=o.code,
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
