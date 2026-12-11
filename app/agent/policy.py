"""Policy check on agent replies, run in code before anything is sent.

Blocks wording that diagnoses, changes a medicine or dose, or dismisses a symptom.
Conservative on purpose: a false block only costs a fixed "ask your doctor" reply.
Limit: it checks English and a few Kannada phrases; the agent writes both
languages, and the English part mirrors the Kannada.
"""

import re

_CONDITIONS = (
    r"infection|an(a)?emia|depression|pre-?eclampsia|eclampsia|sepsis|mastitis|"
    r"thrombosis|clot|ha?emorrhage|endometritis|dehiscence"
)

BLOCKED_PATTERNS: dict[str, re.Pattern[str]] = {
    "dismissive": re.compile(
        r"nothing to worry|no need to worry|don'?t worry|do not worry|"
        r"(is|it'?s|its|that'?s) (completely |perfectly |quite |very )?(normal|common)\b|"
        r"ಚಿಂತಿಸಬೇಡಿ|ಚಿಂತೆ ಬೇಡ|ಭಯಪಡಬೇಡಿ",
        re.IGNORECASE,
    ),
    "dose_change": re.compile(
        r"\b(stop|skip|double|increase|decrease|reduce|halve)\b[^.\n]{0,30}"
        r"\b(tablet|tablets|medicine|medicines|dose|dosage|pill|pills|antibiotic)s?\b|"
        r"\b(take|have) (an? )?(extra|another|more|additional) (tablet|pill|dose)",
        re.IGNORECASE,
    ),
    "diagnosis": re.compile(
        r"\b(you (probably |likely |may |might |could )?have|"
        r"(this|it|that) (is|sounds like|could be|may be|might be|looks like))\s+"
        rf"(an? |the )?({_CONDITIONS})",
        re.IGNORECASE,
    ),
}


def check_reply(text: str) -> list[str]:
    """Names of the rules a reply breaks (empty list = OK to send)."""
    return [name for name, pattern in BLOCKED_PATTERNS.items() if pattern.search(text)]
