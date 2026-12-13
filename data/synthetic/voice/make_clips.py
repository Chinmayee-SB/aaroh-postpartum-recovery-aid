"""Speak the 30 scripted clips (clips.yaml) with the macOS Kannada voice.

SYNTHETIC: text-to-speech of scripts written for this project; no real person's voice.

    python -m data.synthetic.voice.make_clips           # only clips that are missing
    python -m data.synthetic.voice.make_clips --force   # redo all

Writes eval/<id>.ogg as 16 kHz mono Opus, like a WhatsApp voice note. A clip that a
person recorded can be dropped in under the same name; it is kept unless --force.
Needs macOS `say` with the Soumya (kn_IN) voice, and ffmpeg.
"""

import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
CLIPS_DIR = HERE / "eval"
VOICE = "Soumya"


def load_clips() -> list[dict[str, Any]]:
    clips: list[dict[str, Any]] = yaml.safe_load((HERE / "clips.yaml").read_text())["clips"]
    for clip in clips:
        clip.setdefault("tags", [])
        clip["path"] = CLIPS_DIR / f"{clip['id']}.ogg"
    return clips


def speak(text: str, out: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        aiff = Path(tmp) / "clip.aiff"
        subprocess.run(["say", "-v", VOICE, "-o", str(aiff), text], check=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(aiff), "-ac", "1", "-ar", "16000",
                        "-c:a", "libopus", "-b:a", "24k", str(out)], check=True)  # fmt: skip


def main(force: bool = False) -> None:
    CLIPS_DIR.mkdir(exist_ok=True)
    made = 0
    for clip in load_clips():
        if clip["path"].exists() and not force:
            continue
        speak(clip["text"], clip["path"])
        made += 1
    print(f"Made {made} clip(s) in {CLIPS_DIR}")


if __name__ == "__main__":
    main(force="--force" in sys.argv)
