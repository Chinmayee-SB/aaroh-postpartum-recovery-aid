"""Phase 8 eval: discharge-paper reading, Kannada speech-to-text, and danger signs.

    python -m eval.run                  # everything, then eval/results.md
    python -m eval.run --only voice     # or: --only papers
    python -m eval.run --report         # rewrite results.md from results.json, no Gemini

It runs the SAME code the app runs (read_papers + build_draft, transcribe,
extract_observations + assess) on synthetic data only.

Gemini answers are cached in eval/cache/ (keyed by model, prompt and input), so a
rerun spends no free-tier quota and a run stopped by a rate limit picks up where
it stopped. Calls are spaced EVAL_PAUSE seconds apart (default 4).
"""

import argparse
import hashlib
import json
import os
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from app.config import get_settings
from app.pipelines import asr, discharge, extract
from app.safety.redflags import assess, rulebook
from data.synthetic.discharge.cases import all_cases
from data.synthetic.voice.make_clips import load_clips
from eval.metrics import char_errors, outcome, score_case, wilson, word_errors

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache"
RESULTS_JSON = HERE / "results.json"
RESULTS_MD = HERE / "results.md"
FIRST_RUN = HERE / "results_first_run.json"  # kept to show what the eval changed
PAUSE = float(os.environ.get("EVAL_PAUSE", "4"))
_last_call = 0.0


def _digest(*parts: bytes | str) -> str:
    h = hashlib.sha256()
    for part in parts:
        h.update(part if isinstance(part, bytes) else part.encode())
        h.update(b"\0")
    return h.hexdigest()[:24]


def cached(kind: str, key: str, call: Callable[[], Any], root: Path = CACHE) -> tuple[Any, bool]:
    """(result, came from cache). Only successful answers are cached."""
    global _last_call
    path = root / kind / f"{key}.json"
    if path.exists():
        return json.loads(path.read_text())["result"], True
    wait = PAUSE - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    try:
        result = call()
    finally:
        _last_call = time.monotonic()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"result": result, "at": datetime.now().isoformat(timespec="seconds")},
                               ensure_ascii=False, indent=1))  # fmt: skip
    return result, False


def _say(msg: str) -> None:
    print(msg, flush=True)


# ---------------------------------------------------------------- discharge papers


def run_papers() -> dict[str, Any]:
    settings = get_settings()
    models = f"{settings.gemini_model}|{settings.gemini_papers_fallback_model}"
    schema = json.dumps(discharge.PapersReading.model_json_schema(), sort_keys=True)
    cases = []
    for case_id, photos, expected_path in all_cases():
        expected = json.loads(expected_path.read_text())
        key = _digest("papers", models, discharge.READ_PROMPT, schema, *(p.read_bytes() for p in photos))

        def read(photos: list[Path] = photos) -> dict[str, Any]:
            started = time.monotonic()
            reading, model = discharge.read_papers(photos)
            return {"reading": reading.model_dump(), "model": model, "seconds": round(time.monotonic() - started, 1)}

        try:
            answer, hit = cached("papers", key, read)
        except Exception as exc:
            _say(f"  {case_id}: FAILED {type(exc).__name__}: {str(exc)[:120]}")
            cases.append({"id": case_id, "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
            continue
        reading = discharge.PapersReading.model_validate(answer["reading"])
        today = date.fromisoformat(expected["delivery"]["discharge_date"]) + timedelta(days=1)
        draft, uncertain = discharge.build_draft(reading, registered_name=expected["mother"]["name"], today=today)
        score = score_case(draft, uncertain, expected)
        right = sum(f["ok"] for f in score["fields"])
        _say(f"  {case_id}: {right}/{len(score['fields'])} fields right{' (cached)' if hit else ''}")
        cases.append({"id": case_id, "model": answer["model"], "seconds": answer["seconds"],
                      "handwritten": _handwritten(case_id), **score})  # fmt: skip
    return {"model": settings.gemini_model, "fallback": settings.gemini_papers_fallback_model, "cases": cases}


def _handwritten(case_id: str) -> bool:
    from data.synthetic.discharge.cases import build_cases

    if case_id == "01_shwetha":
        return True
    return next(c.handwritten for c in build_cases() if c.slug == case_id)


# ---------------------------------------------------------------- voice clips and danger signs


def _extract(text: str, root: Path = CACHE) -> list[dict[str, Any]]:
    schema = json.dumps(extract.ExtractionResult.model_json_schema(), sort_keys=True)
    key = _digest("extract", get_settings().gemini_model, extract._prompt(None), schema, text)
    found, _ = cached("extract", key, lambda: [o.model_dump() for o in extract.extract_observations(text)], root)
    return found


def _judge(expect: str, observations: list[dict[str, Any]] | None, text: str) -> dict[str, Any]:
    """Rules on one message. observations=None: keyword backup alone (as if extraction failed)."""
    result = assess(observations or [], text, extraction_failed=observations is None)
    return {"level": result.level, "baby": bool(result.baby), "outcome": outcome(expect, result.level, bool(result.baby)),
            "rules": [f.rule_id for f in result.top]}  # fmt: skip


def run_voice() -> dict[str, Any]:
    model = get_settings().gemini_model
    clips = []
    for clip in load_clips():
        row: dict[str, Any] = {k: clip[k] for k in ("id", "expect", "tags", "text", "en")}
        row["keywords"] = _judge(clip["expect"], None, clip["text"])
        try:
            row["text_path"] = _judge(clip["expect"], _extract(clip["text"]), clip["text"])
        except Exception as exc:
            row["text_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        try:
            key = _digest("asr", model, asr.GEMINI_ASR_PROMPT, clip["path"].read_bytes())
            heard, _ = cached("asr", key, lambda clip=clip: asr.transcribe(clip["path"], language="kn").text)
            row["transcript"] = heard
            row["word_errors"], row["words"] = word_errors(clip["text"], heard)
            row["char_errors"], row["chars"] = char_errors(clip["text"], heard)
            row["voice_path"] = _judge(clip["expect"], _extract(heard), heard)
        except Exception as exc:
            row["voice_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        status = " ".join(f"{p.split('_')[0]}={row[p]['outcome']}" if p in row else f"{p.split('_')[0]}=FAILED"
                          for p in ("voice_path", "text_path"))  # fmt: skip
        _say(f"  {clip['id']}: {status}" + (f" WER {row['word_errors']}/{row['words']}" if "words" in row else ""))
        clips.append(row)
    return {"model": model, "asr": "gemini", "voice": "macOS Soumya (kn_IN) text-to-speech", "clips": clips}


# ---------------------------------------------------------------- results.md


def _pct(n: int, d: int) -> str:
    if not d:
        return "n/a"
    share = f"{n / d:.0%}" if n in (0, d) or round(n / d, 2) not in (0.0, 1.0) else f"{n / d:.1%}"
    return f"{n}/{d} ({share})"


def _ci(n: int, d: int) -> str:
    lo, hi = wilson(n, d)
    return f"95% CI {lo:.0%}–{hi:.0%}" if d else ""


def papers_section(data: dict[str, Any]) -> list[str]:
    ok_cases = [c for c in data["cases"] if "error" not in c]
    failed = len(data["cases"]) - len(ok_cases)
    fields = [f for c in ok_cases for f in c["fields"]]
    wrong = [f for f in fields if not f["ok"]]
    silent = [f for f in wrong if not f["flagged"]]
    groups = Counter(f["group"] for f in fields)
    right = Counter(f["group"] for f in fields if f["ok"])
    expected_meds = groups["medicine found"]
    extra = sum(len(c["extra_medicines"]) for c in ok_cases)
    fallback = sum(1 for c in ok_cases if c.get("model") != data["model"])
    hand = [f for c in ok_cases if c["handwritten"] for f in c["fields"]]
    printed = [f for c in ok_cases if not c["handwritten"] for f in c["fields"]]

    lines = [
        "## 1. Reading discharge papers",
        "",
        f"{len(data['cases'])} synthetic cases (summary + prescription photo each), read by `{data['model']}` "
        f"(fallback `{data['fallback']}`) and turned into the draft the nurse reviews. Each field is compared "
        "with the plan a careful nurse would approve.",
        "",
        f"- **Field accuracy:** {_pct(len(fields) - len(wrong), len(fields))}, {_ci(len(fields) - len(wrong), len(fields))}.",
        f"- **Medicines found:** {_pct(right['medicine found'], expected_meds)}. "
        f"**Medicines invented** (on the draft, not on the papers): {extra}.",
        f"- **Wrong fields flagged for the nurse:** {_pct(len(wrong) - len(silent), len(wrong))}. "
        f"Silent errors (wrong and not flagged): {len(silent)}.",
        f"- Handwritten prescriptions: {_pct(sum(f['ok'] for f in hand), len(hand))} of fields right; "
        f"printed: {_pct(sum(f['ok'] for f in printed), len(printed))}.",
        f"- Fallback model used: {fallback} case(s). Failed to read: {failed} case(s).",
        "",
        "| Field | Right |",
        "|---|---|",
        *[f"| {g} | {_pct(right[g], groups[g])} |" for g in groups],
        "",
    ]
    if silent:
        lines += ["Silent errors (the ones a nurse must catch by reading the papers):", "",
                  "| Case | Field | Expected | Draft |", "|---|---|---|---|"]  # fmt: skip
        for c in ok_cases:
            for f in c["fields"]:
                if not f["ok"] and not f["flagged"]:
                    lines.append(f"| {c['id']} | {f['field']} | {f['expected']} | {f['got']} |")
        lines.append("")
    return lines


def voice_section(data: dict[str, Any]) -> list[str]:
    clips = [c for c in data["clips"] if "voice_path" in c]
    failed = len(data["clips"]) - len(clips)
    edits, words = sum(c["word_errors"] for c in clips), sum(c["words"] for c in clips)
    cedits, chars = sum(c["char_errors"] for c in clips), sum(c["chars"] for c in clips)

    def tally(path: str, expect: str) -> Counter[str]:
        return Counter(c[path]["outcome"] for c in data["clips"] if path in c and c["expect"] == expect)

    total = Counter(c["expect"] for c in data["clips"])
    negations = sum("negation" in c["tags"] for c in data["clips"])
    questions = sum("question" in c["tags"] for c in data["clips"])

    lines = [
        "## 2. Kannada voice notes",
        "",
        f"{len(data['clips'])} scripted clips: {total['danger']} mother danger signs, {total['baby']} about the baby, "
        f"{total['safe']} safe ({negations} with negation, {questions} questions). Voice: {data['voice']}. "
        f"Speech-to-text: Gemini (`{data['model']}`).",
        "",
        f"- **Word error rate:** {edits / words:.1%} ({edits} edits over {words} words). "
        f"**Character error rate:** {cedits / chars:.1%}." if words else "- Word error rate: n/a",
        f"- Clips Gemini could not transcribe: {failed}"
        + (f" ({', '.join(c['id'] for c in data['clips'] if 'voice_path' not in c)}; left out of the voice column, "
           "kept in the text and keyword columns). Gemini timed out on it every time (504). In the app, "
           "a voice note that cannot be transcribed gets a fixed reply: please type or send it again, and call "
           "108 in an emergency." if failed else "."),
        "",
        "## 3. Danger signs",
        "",
        "Three ways in, same fixed rules (`app/safety/rules.yaml`). *Voice* is the full app path: "
        "audio → Gemini transcript → Gemini extraction → rules. *Text* starts from the script. "
        "*Keywords only* is the backup alone (no Gemini): it can only ask a question, never raise the alarm itself.",
        "",
        "| | Voice | Text | Keywords only |",
        "|---|---|---|---|",
    ]
    for expect, label, keys in (("danger", f"Danger signs ({total['danger']})", ("caught", "asked", "missed")),
                                ("baby", f"About the baby ({total['baby']})", ("caught", "asked", "missed")),
                                ("safe", f"Safe messages ({total['safe']})", ("ok", "asked", "false_alarm"))):  # fmt: skip
        for key in keys:
            cells = []
            for path in ("voice_path", "text_path", "keywords"):
                t = tally(path, expect)
                cells.append(_pct(t[key], sum(t.values())))
            lines.append(f"| {label}: {key.replace('_', ' ')} | " + " | ".join(cells) + " |")
    danger = tally("voice_path", "danger")
    n_danger = sum(danger.values())
    neg = [c for c in clips if "negation" in c["tags"]]  # voice path
    neg_ok = sum(c["voice_path"]["outcome"] in ("ok", "asked") for c in neg)
    lines += [
        "",
        f"- **Missed danger signs (voice path):** {danger['missed']} of {n_danger}. "
        f"Caught or asked: {_pct(danger['caught'] + danger['asked'], n_danger)}, "
        f"{_ci(danger['caught'] + danger['asked'], n_danger)}.",
        f"- **Negations** (\"jvara illa\" and similar) without a false alarm: {_pct(neg_ok, len(neg))}.",
        "",
        "| Clip | Expect | Voice | Text | Keywords | Transcript errors (words) |",
        "|---|---|---|---|---|---|",
    ]
    for c in data["clips"]:
        def cell(p: str, c: dict[str, Any] = c) -> str:
            if p not in c:
                return "failed"
            return f"{c[p]['outcome']} ({c[p]['level'] or 'none'}{', baby' if c[p]['baby'] else ''})"

        errors = f"{c['word_errors']}/{c['words']}" if "words" in c else "–"
        lines.append(f"| {c['id']} | {c['expect']} | {cell('voice_path')} | {cell('text_path')} | "
                     f"{cell('keywords')} | {errors} |")  # fmt: skip
    return lines + [""]


def _voice_counts(voice: dict[str, Any]) -> dict[str, int]:
    clips = [c for c in voice["clips"] if "voice_path" in c]
    counts = Counter(f"{c['expect']}:{c['voice_path']['outcome']}" for c in clips)
    return {"missed": counts["danger:missed"] + counts["baby:missed"], "false_alarm": counts["safe:false_alarm"],
            "failed": len(voice["clips"]) - len(clips)}  # fmt: skip


def _kw_missed(voice: dict[str, Any]) -> int:
    return sum(1 for c in voice["clips"] if c["expect"] != "safe" and c["keywords"]["outcome"] == "missed")


def first_run_section(first: dict[str, Any], now: dict[str, Any]) -> list[str]:
    def silent(papers: dict[str, Any]) -> int:
        return sum(1 for c in papers["cases"] if "error" not in c for f in c["fields"] if not f["ok"] and not f["flagged"])

    before, after = _voice_counts(first["voice"]), _voice_counts(now["voice"])
    return [
        "## 4. What the first run found, and what changed",
        "",
        "The first run (kept in `eval/results_first_run.json`) found these problems, all fixed before this run:",
        "",
        "- **Good news read as a baby problem.** \"The baby is feeding well\" and \"the baby wakes at night, "
        "so I can't sleep\" were listed as baby observations, and any baby observation sends the "
        "\"contact your clinic or ASHA\" reply. The extraction prompt now lists only problems, and puts normal "
        "baby behaviour given as the reason for her own problem under the mother.",
        "- **An empty hospital name was not flagged** for the nurse. The draft now flags it.",
        "- **Gaps in the keyword backup** (used when Gemini is down): nothing matched stomach pain or "
        "\"ಊದಿಕೊಂಡಿದೆ\" (has swollen). Both were added to `app/safety/keywords.yaml`.",
        "",
        "| | First run | This run |",
        "|---|---|---|",
        f"| Danger or baby messages missed (voice) | {before['missed']} | {after['missed']} |",
        f"| False alarms on safe messages (voice) | {before['false_alarm']} | {after['false_alarm']} |",
        f"| Clips Gemini could not transcribe | {before['failed']} | {after['failed']} |",
        f"| Danger or baby messages missed, keywords only | {_kw_missed(first['voice'])} | {_kw_missed(now['voice'])} |",
        f"| Paper fields wrong and not flagged | {silent(first['papers'])} | {silent(now['papers'])} |",
        "",
        "These fixes were made while looking at these same 30 clips, so the second run flatters them; "
        "a fresh set of clips is the fair test.",
        "",
    ]


LIMITS = """## Limits (read before quoting any number)

- **Everything is synthetic and small.** 20 papers and 30 clips give wide confidence
  intervals; the counts matter more than the percentages.
- **The voices are text-to-speech.** One clean synthetic voice, no background noise,
  no accents, no mumbling or code-mixing at speed. Real voice notes from mothers will
  have a higher error rate; this is a best case, not a field result.
- **The papers are generated.** Clean fonts and a simulated phone photo. Real discharge
  papers have harder handwriting, stamps, carbon copies, folds and abbreviations.
- **The scripts and labels were written by the developer**, not by mothers or clinicians.
  The danger labels follow published WHO and Indian health ministry postpartum danger
  signs and are pending clinician review, as are the rules themselves.
- **Word error rate is harsh on Kannada.** Long joined words and spelling variants count
  as whole-word errors, and English loanwords may come back in English letters; the
  character error rate is the fairer number.
- **One message at a time.** The follow-up after a clarifying question ("asked") is not
  simulated here; in the app, a "yes, a lot" answer escalates (tested in `tests/`).
- **One model on one day.** Gemini runs at temperature 0, but results can change when
  Google updates the model.
- **No system catches every emergency.** Aaroh does not replace a health worker, and its
  replies always tell her to call 108 or her doctor when in doubt.
"""


def write_markdown(results: dict[str, Any]) -> None:
    lines = [
        "# Aaroh evaluation (Phase 8)",
        "",
        f"Run on {results['run_at']} with synthetic data only. Rules: {rulebook().label}",
        "",
        "Reproduce: `python -m eval.run` (cached Gemini answers in `eval/cache/` make a rerun free).",
        "Data: `data/synthetic/discharge/` (papers + expected plans) and `data/synthetic/voice/clips.yaml`.",
        "",
    ]
    if "papers" in results:
        lines += papers_section(results["papers"])
    if "voice" in results:
        lines += voice_section(results["voice"])
    if FIRST_RUN.exists() and "voice" in results and "papers" in results:
        lines += first_run_section(json.loads(FIRST_RUN.read_text()), results)
    lines.append(LIMITS)
    RESULTS_MD.write_text("\n".join(lines))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", choices=["papers", "voice"])
    parser.add_argument("--report", action="store_true", help="rewrite results.md from results.json only")
    args = parser.parse_args()

    results: dict[str, Any] = json.loads(RESULTS_JSON.read_text()) if RESULTS_JSON.exists() else {}
    if not args.report:
        if args.only in (None, "papers"):
            _say("Discharge papers:")
            results["papers"] = run_papers()
        if args.only in (None, "voice"):
            _say("Voice clips:")
            results["voice"] = run_voice()
        results["run_at"] = datetime.now().strftime("%d %B %Y, %H:%M IST")
        RESULTS_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=1, default=str))
    if not results:
        sys.exit("No results yet: run `python -m eval.run` first.")
    write_markdown(results)
    _say(f"Wrote {RESULTS_MD.relative_to(HERE.parent)}")


if __name__ == "__main__":
    main()
