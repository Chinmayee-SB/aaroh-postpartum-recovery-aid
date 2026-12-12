"""Speech-to-text for her voice notes.

    transcribe(audio_path, language="kn") -> Transcript

1. ffmpeg converts any voice note (WhatsApp OGG/Opus, browser WebM, MP3...) to
   16 kHz mono 16-bit WAV, cut at `asr_max_seconds`.
2. Gemini transcribes the WAV (Kannada script, English words kept as spoken).
3. The WAV copy is always deleted here. The caller deletes the original upload.

The provider sits behind the small `SpeechToText` protocol, so another engine
(see docs/PRODUCTION.md) can be dropped in without touching the graph.
"""

import base64
import logging
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from langchain_core.messages import HumanMessage

from app.config import get_settings
from app.llm import get_chat_model, message_text

log = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
NO_SPEECH = "NO_SPEECH"


class ASRError(RuntimeError):
    """The voice note could not be turned into text. Callers send a fixed reply."""


@dataclass(frozen=True)
class Transcript:
    text: str
    provider: str  # e.g. "gemini"
    language: str
    seconds: float  # time spent transcribing (not audio length)


class SpeechToText(Protocol):
    name: str

    def transcribe(self, wav: Path, language: str) -> str:
        """Return the transcript, "" if there is no speech; raise ASRError on failure."""
        ...


# ---------------------------------------------------------------- ffmpeg


def to_wav(src: Path, dst_dir: Path | None = None) -> Path:
    """Convert a voice note to 16 kHz mono PCM WAV. Raises ASRError on failure."""
    folder = dst_dir or get_settings().uploads_dir
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / f"{uuid4().hex}.wav"
    cmd = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(src),
        "-t", str(get_settings().asr_max_seconds),
        "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le",
        str(dst),
    ]  # fmt: skip
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=30)
    except FileNotFoundError as exc:
        raise ASRError("ffmpeg is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        dst.unlink(missing_ok=True)
        raise ASRError("ffmpeg timed out") from exc
    except subprocess.CalledProcessError as exc:
        dst.unlink(missing_ok=True)
        detail = exc.stderr.decode(errors="replace").strip().splitlines()[-1:] or ["?"]
        raise ASRError(f"ffmpeg could not read the audio: {detail[0]}") from exc
    if not dst.exists() or dst.stat().st_size <= 44:  # 44 bytes = WAV header only
        dst.unlink(missing_ok=True)
        raise ASRError("the audio is empty")
    return dst


# ---------------------------------------------------------------- Gemini

_LANGUAGE_NAMES = {"kn": "Kannada", "hi": "Hindi", "en": "English"}

GEMINI_ASR_PROMPT = """Transcribe this voice note exactly as spoken.
It is from a new mother in Karnataka, India. She mostly speaks {language} and may mix in English words.
- Write {language} words in {language} script and English words in English letters.
- Do not translate, summarise, correct or add anything. Keep words like "illa" (no) exactly.
- Output only the transcript, nothing else.
- If there is no speech, output exactly: {no_speech}"""


class GeminiASR:
    name = "gemini"

    def transcribe(self, wav: Path, language: str) -> str:
        prompt = GEMINI_ASR_PROMPT.format(
            language=_LANGUAGE_NAMES.get(language, language), no_speech=NO_SPEECH
        )
        message = HumanMessage(
            content=[
                {"type": "text", "text": prompt},
                {
                    "type": "audio",
                    "base64": base64.b64encode(wav.read_bytes()).decode(),
                    "mime_type": "audio/wav",
                },
            ]
        )
        try:
            text = message_text(get_chat_model(temperature=0.0).invoke([message]))
        except Exception as exc:  # LLMUnavailable, quota, network
            raise ASRError(f"Gemini transcription failed: {type(exc).__name__}") from exc
        return "" if text.strip().rstrip(".") == NO_SPEECH else text.strip()


# ---------------------------------------------------------------- interface


def default_provider() -> SpeechToText:
    return GeminiASR()


def transcribe(audio_path: Path, language: str = "kn", provider: SpeechToText | None = None) -> Transcript:
    """Voice note -> text. Raises ASRError if it cannot be read or holds no speech."""
    engine = provider or default_provider()
    wav = to_wav(audio_path)
    started = time.monotonic()
    try:
        text = engine.transcribe(wav, language)
    finally:
        wav.unlink(missing_ok=True)
    seconds = time.monotonic() - started
    if not text:
        log.info("asr: %s heard no speech (%.1fs)", engine.name, seconds)
        raise ASRError("no speech in the voice note")
    log.info("asr: %s, %d chars in %.1fs", engine.name, len(text), seconds)
    return Transcript(text=text, provider=engine.name, language=language, seconds=seconds)
