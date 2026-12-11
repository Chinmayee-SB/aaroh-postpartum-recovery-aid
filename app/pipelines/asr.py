"""Speech-to-text for her voice notes, behind one interface.

    transcribe(audio_path, language="kn") -> Transcript

1. ffmpeg converts any voice note (WhatsApp OGG/Opus, browser WebM, MP3...) to
   16 kHz mono 16-bit WAV, cut at `asr_max_seconds`.
2. Providers are tried in order: Bhashini (only when its keys are set), then
   Gemini audio. The first non-empty transcript wins.
3. The WAV copy is always deleted here. The caller deletes the original upload.

Providers share the `SpeechToText` protocol, so the Phase 8 evaluation can run
each one on the same clips and compare word error rates.
"""

import base64
import logging
import subprocess
from uuid import uuid4
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx
from langchain_core.messages import HumanMessage

from app.config import get_settings
from app.llm import get_chat_model, message_text
from app.retry import RetryError, with_retry

log = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
NO_SPEECH = "NO_SPEECH"


class ASRError(RuntimeError):
    """The voice note could not be turned into text. Callers send a fixed reply."""


@dataclass(frozen=True)
class Transcript:
    text: str
    provider: str  # "bhashini" | "gemini"
    language: str
    seconds: float  # time spent transcribing (not audio length)


class SpeechToText(Protocol):
    name: str

    def available(self) -> bool: ...

    def transcribe(self, wav: Path, language: str) -> str: ...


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


# ---------------------------------------------------------------- Bhashini


class _Retryable(Exception):
    """Network error, 429 or 5xx: worth another try."""


@dataclass(frozen=True)
class _Pipeline:
    callback_url: str
    auth_name: str
    auth_value: str
    service_id: str


class BhashiniASR:
    """Bhashini (ULCA) ASR: a config call finds the Kannada service, then a
    compute call sends base64 WAV. The config result is cached per language."""

    name = "bhashini"

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(timeout=30)
        self._pipelines: dict[str, _Pipeline] = {}
        self._lock = threading.Lock()

    def available(self) -> bool:
        s = get_settings()
        return bool(
            s.bhashini_user_id
            and s.bhashini_user_id.get_secret_value().strip()
            and s.bhashini_api_key
            and s.bhashini_api_key.get_secret_value().strip()
        )

    def _post(self, url: str, *, headers: dict[str, str], body: dict) -> dict:
        try:
            response = self._client.post(url, headers=headers, json=body)
        except httpx.TransportError as exc:
            raise _Retryable(f"network: {type(exc).__name__}") from exc
        if response.status_code == 429 or response.status_code >= 500:
            raise _Retryable(f"HTTP {response.status_code}")
        if response.status_code >= 400:
            # Not retried (bad key, unsupported language...). Body may explain; no secrets in it.
            raise ASRError(f"Bhashini HTTP {response.status_code}: {response.text[:200]}")
        return response.json()

    def _pipeline(self, language: str) -> _Pipeline:
        with self._lock:
            if language in self._pipelines:
                return self._pipelines[language]
        s = get_settings()
        assert s.bhashini_user_id and s.bhashini_api_key
        body = {
            "pipelineTasks": [
                {"taskType": "asr", "config": {"language": {"sourceLanguage": language}}}
            ],
            "pipelineRequestConfig": {"pipelineId": s.bhashini_pipeline_id},
        }
        headers = {
            "userID": s.bhashini_user_id.get_secret_value(),
            "ulcaApiKey": s.bhashini_api_key.get_secret_value(),
        }
        data = with_retry(
            lambda: self._post(s.bhashini_config_url, headers=headers, body=body),
            what="Bhashini config call",
            retry_on=(_Retryable,),
        )
        try:
            endpoint = data["pipelineInferenceAPIEndPoint"]
            configs = next(
                c["config"] for c in data["pipelineResponseConfig"] if c["taskType"] == "asr"
            )
            service_id = next(
                c["serviceId"]
                for c in configs
                if c.get("language", {}).get("sourceLanguage") == language
            )
            pipeline = _Pipeline(
                callback_url=endpoint["callbackUrl"],
                auth_name=endpoint["inferenceApiKey"]["name"],
                auth_value=endpoint["inferenceApiKey"]["value"],
                service_id=service_id,
            )
        except (KeyError, StopIteration, TypeError) as exc:
            raise ASRError(f"Bhashini has no ASR service for '{language}'") from exc
        with self._lock:
            self._pipelines[language] = pipeline
        return pipeline

    def transcribe(self, wav: Path, language: str) -> str:
        pipeline = self._pipeline(language)
        body = {
            "pipelineTasks": [
                {
                    "taskType": "asr",
                    "config": {
                        "language": {"sourceLanguage": language},
                        "serviceId": pipeline.service_id,
                        "audioFormat": "wav",
                        "samplingRate": SAMPLE_RATE,
                    },
                }
            ],
            "inputData": {"audio": [{"audioContent": base64.b64encode(wav.read_bytes()).decode()}]},
        }
        headers = {pipeline.auth_name: pipeline.auth_value}
        try:
            data = with_retry(
                lambda: self._post(pipeline.callback_url, headers=headers, body=body),
                what="Bhashini ASR call",
                retry_on=(_Retryable,),
            )
        except ASRError:
            with self._lock:  # key may have rotated: fetch the config again next time
                self._pipelines.pop(language, None)
            raise
        try:
            if "pipelineResponse" in data:
                task = next(t for t in data["pipelineResponse"] if t["taskType"] == "asr")
            else:
                task = data
            return (task["output"][0]["source"] or "").strip()
        except (KeyError, IndexError, StopIteration, TypeError) as exc:
            raise ASRError("Bhashini returned an unexpected response") from exc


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

    def available(self) -> bool:
        key = get_settings().gemini_api_key
        return bool(key and key.get_secret_value().strip())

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

_bhashini = BhashiniASR()
_gemini = GeminiASR()


def default_providers() -> list[SpeechToText]:
    return [_bhashini, _gemini]


def transcribe(
    audio_path: Path,
    language: str = "kn",
    providers: list[SpeechToText] | None = None,
) -> Transcript:
    """Voice note -> text. Tries each available provider; raises ASRError if none works."""
    wav = to_wav(audio_path)
    errors: list[str] = []
    try:
        for provider in providers if providers is not None else default_providers():
            if not provider.available():
                continue
            started = time.monotonic()
            try:
                text = provider.transcribe(wav, language)
            except (ASRError, RetryError) as exc:
                log.warning("asr: %s failed: %s", provider.name, exc)
                errors.append(f"{provider.name}: {exc}")
                continue
            seconds = time.monotonic() - started
            if not text:
                log.info("asr: %s heard no speech (%.1fs)", provider.name, seconds)
                errors.append(f"{provider.name}: no speech")
                continue
            log.info("asr: %s, %d chars in %.1fs", provider.name, len(text), seconds)
            return Transcript(text=text, provider=provider.name, language=language, seconds=seconds)
    finally:
        wav.unlink(missing_ok=True)
    raise ASRError("; ".join(errors) or "no speech-to-text provider is configured")
