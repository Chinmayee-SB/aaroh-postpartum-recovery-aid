"""Make the calm voice note (replies.CALM_VOICE_SCRIPT).

    python -m app.support.make_voice                     # the macOS Kannada voice
    python -m app.support.make_voice my_recording.m4a    # a person's recording of the script

Writes two copies of the same voice:
- app/support/calm_kn.ogg: 16 kHz mono Opus, sent on WhatsApp as a voice note;
- app/support/calm_kn.m4a: AAC, played in the simulator (Safari cannot play OGG).
A recording is trimmed of silence at the start and end and evened out in loudness.
A familiar human voice (a nurse or ASHA) is better than the Mac voice.
"""

import subprocess
import sys
from pathlib import Path

from app.agent.replies import CALM_VOICE_SCRIPT
from app.support.mood import CALM_VOICE, CALM_VOICE_WEB
from data.synthetic.voice.make_clips import speak

# Trim silence at both ends (reverse, trim the start, reverse back), then even out the loudness.
_TIDY = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.3,areverse,"
         "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.5,areverse,"
         "loudnorm=I=-18:TP=-2")  # fmt: skip


def _ffmpeg(src: Path, out: Path, codec: list[str], tidy: bool) -> None:
    filters = ["-af", _TIDY] if tidy else []
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), *filters, "-ac", "1", *codec, str(out)],
                   check=True)  # fmt: skip


def make(recording: Path | None = None) -> None:
    if recording is None:
        speak(CALM_VOICE_SCRIPT, CALM_VOICE)
    else:
        _ffmpeg(recording, CALM_VOICE, ["-ar", "16000", "-c:a", "libopus", "-b:a", "32k"], tidy=True)
    _ffmpeg(CALM_VOICE, CALM_VOICE_WEB, ["-ar", "44100", "-c:a", "aac", "-b:a", "64k"], tidy=False)


if __name__ == "__main__":
    source = Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else None
    if source is not None and not source.is_file():
        sys.exit(f"No such file: {source}")
    make(source)
    seconds = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                              str(CALM_VOICE)], capture_output=True, text=True, check=True).stdout.strip()  # fmt: skip
    print(f"Wrote {CALM_VOICE.name} (WhatsApp) and {CALM_VOICE_WEB.name} (simulator), {float(seconds):.0f} s")
