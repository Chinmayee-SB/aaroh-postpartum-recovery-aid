"""Try your own recordings: what Aaroh hears and what it would do with each one.

    python -m eval.try_clips

1. Save voice notes in data/synthetic/voice/mine/ (any of: .ogg .opus .m4a .mp3 .wav
   .webm .aac). That folder is git-ignored: your voice is never committed.
2. Optional: data/synthetic/voice/mine/mine.yaml says what each clip should be, to get
   a word error rate and a pass/fail:

       clips:
         - {file: fever.m4a, said: "ನಿನ್ನೆಯಿಂದ ಜ್ವರ ಇದೆ", expect: danger}   # danger | baby | safe

For each clip it prints the transcript, what was extracted, the level set by the fixed
rules, and the kind of reply she would get. Same code as the app; answers are cached
in mine/.cache, so running it again is free. Record only made-up content: the free
Gemini tier may let Google use what it receives.
"""

from pathlib import Path
from typing import Any

import yaml

from app.config import get_settings
from app.pipelines import asr
from app.safety.redflags import assess
from eval.metrics import outcome, word_errors
from eval.run import _digest, _extract, cached

MINE = Path(__file__).resolve().parent.parent / "data" / "synthetic" / "voice" / "mine"
CACHE = MINE / ".cache"
AUDIO = {".ogg", ".opus", ".m4a", ".mp3", ".wav", ".webm", ".aac"}

REPLY = {
    "emergency": "EMERGENCY safety reply (call 108 now) + alerts to her chosen contacts",
    "urgent": "URGENT safety reply (see a doctor today) + alerts to her chosen contacts",
    "unclear": "one clarifying question",
    "monitor": "agent answers; symptom logged to her timeline",
    None: "agent answers normally",
}


def _labels() -> dict[str, dict[str, Any]]:
    manifest = MINE / "mine.yaml"
    if not manifest.exists():
        return {}
    clips = (yaml.safe_load(manifest.read_text()) or {}).get("clips") or []
    return {c["file"]: c for c in clips if "file" in c}


def main() -> None:
    MINE.mkdir(parents=True, exist_ok=True)
    # calm_voice.* is the calm voice note recording (app/support/make_voice.py), not a test clip.
    files = sorted(p for p in MINE.iterdir() if p.suffix.lower() in AUDIO and p.stem != "calm_voice")
    if not files:
        print(f"No recordings yet. Save voice notes in {MINE}")
        return
    labels = _labels()
    model = get_settings().gemini_model
    for path in files:
        label = labels.get(path.name, {})
        print(f"\n== {path.name}")
        try:
            key = _digest("asr", model, asr.GEMINI_ASR_PROMPT, path.read_bytes())
            heard, _ = cached("asr", key, lambda path=path: asr.transcribe(path, language="kn").text, CACHE)
            found = _extract(heard, CACHE)
        except Exception as exc:
            print(f"   FAILED: {type(exc).__name__}: {str(exc)[:160]}")
            print("   In the app: 'could not hear, please type or send again; call 108 in an emergency'")
            continue
        print(f"   heard:     {heard}")
        if label.get("said"):
            edits, words = word_errors(label["said"], heard)
            print(f"   said:      {label['said']}   ({edits}/{words} words wrong)")
        for o in found:
            neg = "NOT " if o["negated"] else ""
            print(f"   found:     {neg}{o['symptom']} ({o['code']}, {o['subject']}, {o['severity']})")
        if not found:
            print("   found:     nothing health-related")
        result = assess(found, heard)
        reply = REPLY[result.level]
        if any(f.flag for f in result.findings if f.level == "monitor"):
            reply += "; dashboard alert for the health worker"
        if any(f.extra for f in result.findings) and result.level in ("monitor", None, "unclear"):
            reply += "; Tele-MANAS 14416 helpline line added"
        if result.level != "emergency" and any(f.support == "mood" for f in result.findings):
            reply += "; call offer ('send 1'), calm voice note, small steps for 5 days"
        if result.baby:
            reply += "; baby hand-off ('contact your clinic or ASHA') + flag for the health worker"
        rules = ", ".join(f.rule_id for f in result.top)
        print(f"   level:     {result.level or 'none'}{f' ({rules})' if rules else ''}")
        print(f"   reply:     {reply}")
        if label.get("expect"):
            verdict = outcome(label["expect"], result.level, bool(result.baby))
            good = verdict in ("caught", "ok")
            print(f"   expected:  {label['expect']} -> {verdict.replace('_', ' ')} {'✓' if good else '✗'}")


if __name__ == "__main__":
    main()
