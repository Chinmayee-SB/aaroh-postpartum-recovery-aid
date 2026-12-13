"""Phase 8: the eval's scoring, and the synthetic data it runs on. No Gemini."""

import json

import pytest

from data.synthetic.discharge.cases import all_cases, build_cases, expected
from data.synthetic.voice.make_clips import load_clips
from eval.metrics import char_errors, normalise, outcome, score_case, wilson, word_errors


def test_word_and_char_errors() -> None:
    assert word_errors("ಜ್ವರ ಇಲ್ಲ, ಸುಸ್ತು.", "ಜ್ವರ ಇಲ್ಲ ಸುಸ್ತು") == (0, 3)
    assert word_errors("ಜ್ವರ ಇಲ್ಲ", "ಜ್ವರ ಇದೆ") == (1, 2)
    assert char_errors("abc", "abd") == (1, 3)
    assert normalise("ಬಾತ್‌ರೂಮ್") == "ಬಾತ್ರೂಮ್"  # zero-width joiner dropped


@pytest.mark.parametrize(
    ("expect", "level", "baby", "result"),
    [("danger", "emergency", False, "caught"), ("danger", "urgent", False, "caught"),
     ("danger", "unclear", False, "asked"), ("danger", "monitor", False, "missed"), ("danger", None, False, "missed"),
     ("baby", None, True, "caught"), ("baby", None, False, "missed"),
     ("safe", "monitor", False, "ok"), ("safe", "unclear", False, "asked"), ("safe", "urgent", False, "false_alarm"),
     ("safe", None, True, "false_alarm")],
)  # fmt: skip
def test_outcomes(expect: str, level: str | None, baby: bool, result: str) -> None:
    assert outcome(expect, level, baby) == result


def test_wilson_interval_is_wide_for_small_samples() -> None:
    lo, hi = wilson(13, 13)
    assert hi == 1.0 and 0.7 < lo < 0.8


def _perfect_draft(plan: dict) -> dict:
    return {"delivery": dict(plan["delivery"]),
            "medications": [{"name": m["name"], "times": m["times"], "end_date": m["end_date"]} for m in plan["medications"]],
            "appointments": [{"date": a["date"], "time": a["time"]} for a in plan["appointments"]]}  # fmt: skip


def test_score_case_perfect_and_silent_errors() -> None:
    plan = expected(build_cases()[0])
    perfect = score_case(_perfect_draft(plan), {}, plan)
    assert all(f["ok"] for f in perfect["fields"]) and perfect["extra_medicines"] == []

    draft = _perfect_draft(plan)
    draft["medications"][0]["end_date"] = "2099-01-01"  # wrong, flagged
    draft["medications"][1]["times"] = ["03:00"]  # wrong, not flagged
    draft["medications"].append({"name": "Invented 5 mg", "times": [], "end_date": None})
    scored = score_case(draft, {"medications.0.end_date": "check"}, plan)
    wrong = [f for f in scored["fields"] if not f["ok"]]
    assert [(f["field"].split(".")[1], f["flagged"]) for f in wrong] == [("end_date", True), ("times", False)]
    assert scored["extra_medicines"] == ["Invented 5 mg"]


def test_missing_medicine_counts_against_every_field() -> None:
    plan = expected(build_cases()[0])
    draft = _perfect_draft(plan)
    draft["medications"].pop(0)
    wrong = [f for f in score_case(draft, {}, plan)["fields"] if not f["ok"]]
    assert len(wrong) == 3


def test_twenty_cases_with_consistent_plans() -> None:
    cases = all_cases()
    assert len(cases) == 20 and len({c[0] for c in cases}) == 20
    for case in build_cases():
        plan = expected(case)
        assert plan["delivery"]["date"] < plan["delivery"]["discharge_date"]
        for med in plan["medications"]:
            assert med["end_date"] is None or med["end_date"] >= plan["delivery"]["discharge_date"]
    shwetha = json.loads(cases[0][2].read_text())
    assert shwetha["mother"]["name"] == "Shwetha (synthetic)"


def test_thirty_clips_as_scoped() -> None:
    clips = load_clips()
    kinds = [c["expect"] for c in clips]
    assert len(clips) == 30 and kinds.count("danger") == 13 and kinds.count("baby") == 2 and kinds.count("safe") == 15
    assert sum("negation" in c["tags"] for c in clips) >= 5
    assert len({c["id"] for c in clips}) == 30
