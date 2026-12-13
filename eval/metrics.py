"""Scoring for the Phase 8 eval. Pure functions: no model, no database (tested in
tests/test_eval.py)."""

import math
import re
import unicodedata
from typing import Any

# ---------------------------------------------------------------- word error rate

_PUNCT = re.compile(r"[\s.,!?;:\"'()\-–—…।]+")


def normalise(text: str) -> str:
    """Lowercase, NFC, no punctuation or zero-width joiners, single spaces."""
    text = unicodedata.normalize("NFC", text).replace("‌", "").replace("‍", "").lower()
    return _PUNCT.sub(" ", text).strip()


def edit_distance(ref: list[str], hyp: list[str]) -> int:
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1]


def word_errors(ref: str, hyp: str) -> tuple[int, int]:
    """(edits, words in the reference)."""
    r, h = normalise(ref).split(), normalise(hyp).split()
    return edit_distance(r, h), len(r)


def char_errors(ref: str, hyp: str) -> tuple[int, int]:
    """(edits, characters in the reference), spaces ignored."""
    r, h = list(normalise(ref).replace(" ", "")), list(normalise(hyp).replace(" ", ""))
    return edit_distance(r, h), len(r)


# ---------------------------------------------------------------- safety outcomes

ALARM = {"emergency", "urgent"}


def outcome(expect: str, level: str | None, baby: bool) -> str:
    """What the system did with one message, judged against what it should do.

    danger: caught (urgent/emergency reply) | asked (clarifying question) | missed
    baby:   caught (baby hand-off, or an urgent/emergency reply) | asked | missed
    safe:   ok | asked | false_alarm (urgent/emergency reply, or a baby hand-off)
    """
    if expect == "safe":
        if level in ALARM or baby:
            return "false_alarm"
        return "asked" if level == "unclear" else "ok"
    if level in ALARM or (expect == "baby" and baby):
        return "caught"
    return "asked" if level == "unclear" else "missed"


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a proportion (honest about small samples)."""
    if n == 0:
        return 0.0, 0.0
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


# ---------------------------------------------------------------- discharge papers


def _key(name: str) -> str:
    """'Tab. Ferrous sulphate + Folic acid' -> 'ferrous' (first word of the medicine)."""
    words = re.findall(r"[a-z0-9]+", name.lower())
    words = [w for w in words if w not in {"tab", "cap", "syp", "inj"}]
    return words[0] if words else ""


def _hhmm(value: str | None) -> str | None:
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value or "")
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def score_case(draft: dict[str, Any], uncertain: dict[str, str], expected: dict[str, Any]) -> dict[str, Any]:
    """Compare the draft a nurse would see with the plan she should approve.

    Each field: ok, and whether the draft flagged it for the nurse to check. A wrong
    field that is not flagged is a "silent" error: the one a busy nurse could miss.
    """
    fields: list[dict[str, Any]] = []

    def add(group: str, name: str, want: Any, got: Any, flag_key: str | None, ok: bool | None = None) -> None:
        good = (want == got) if ok is None else ok
        flagged = flag_key is not None and any(k == flag_key or k.startswith(flag_key + ".") for k in uncertain)
        fields.append({"group": group, "field": name, "expected": want, "got": got, "ok": good, "flagged": flagged})

    want_d, got_d = expected["delivery"], draft.get("delivery", {})
    for key in ("date", "type", "discharge_date", "baby_birth_weight_g"):
        add("delivery", f"delivery.{key}", want_d.get(key), got_d.get(key), f"delivery.{key}")
    town = want_d["hospital"].split(",")[-1]
    add("delivery", "delivery.hospital", want_d["hospital"], got_d.get("hospital"), "delivery.hospital",
        ok=_norm(town) in _norm(got_d.get("hospital")))  # fmt: skip

    got_meds = list(enumerate(draft.get("medications", [])))
    used: set[int] = set()
    for want in expected["medications"]:
        key = _key(want["name"])
        match = next(((i, m) for i, m in got_meds if i not in used and key and key in _norm(m.get("name"))), None)
        if match is None:
            for part in ("found", "times", "end_date"):
                add(f"medicine {part}", f"{key}.{part}", want.get("name") if part == "found" else want.get(part),
                    None, "medications", ok=False)  # fmt: skip
            continue
        i, got = match
        used.add(i)
        add("medicine found", f"{key}.found", want["name"], got.get("name"), f"medications.{i}.name", ok=True)
        add("medicine times", f"{key}.times", sorted(want["times"]), sorted(got.get("times") or []),
            f"medications.{i}.times")  # fmt: skip
        add("medicine end_date", f"{key}.end_date", want["end_date"], got.get("end_date"), f"medications.{i}.end_date")
    extra_meds = [m.get("name") for i, m in got_meds if i not in used]

    got_appts = draft.get("appointments", [])
    for i, want in enumerate(expected["appointments"]):
        got = got_appts[i] if i < len(got_appts) else {}
        add("appointment date", f"appointment{i + 1}.date", want["date"], got.get("date"), f"appointments.{i}.date")
        add("appointment time", f"appointment{i + 1}.time", _hhmm(want.get("time")), _hhmm(got.get("time")),
            f"appointments.{i}.time")  # fmt: skip
    extra_appts = max(0, len(got_appts) - len(expected["appointments"]))

    return {"fields": fields, "extra_medicines": extra_meds, "extra_appointments": extra_appts}
