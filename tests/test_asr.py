"""Speech-to-text: ffmpeg conversion, the Gemini transcriber, and the voice-note
path through the conversation graph. No test reaches a real service."""

import json
import shutil
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
from sqlmodel import Session, col, select

from app.agent import replies
from app.config import get_settings
from app.models import AuditLog, Direction, Message, Observation
from app.pipelines import asr
from app.pipelines.asr import ASRError, GeminiASR, to_wav, transcribe
from app.pipelines.extract import ExtractedObservation
from app.retry import RetryError, with_retry
from data.synthetic.seed import LAKSHMI_PHONE
from tests.conftest import KANNADA_CLIP, FakeASR, FakeChatModel


@pytest.fixture
def clip(tmp_path: Path) -> Path:
    """A copy of the synthetic clip (the pipeline deletes uploads after use)."""
    dst = tmp_path / "uploads" / "note.ogg"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(KANNADA_CLIP, dst)
    return dst


@pytest.fixture(autouse=True)
def _uploads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "uploads_dir", tmp_path / "uploads")


# ---------------------------------------------------------------- ffmpeg


def test_to_wav_makes_16k_mono_pcm(clip: Path) -> None:
    wav = to_wav(clip)
    try:
        with wave.open(str(wav)) as w:
            assert (w.getnchannels(), w.getframerate(), w.getsampwidth()) == (1, 16000, 2)
            assert w.getnframes() > 16000  # over a second of speech
    finally:
        wav.unlink()


def test_to_wav_rejects_garbage_and_leaves_nothing(tmp_path: Path) -> None:
    bad = tmp_path / "uploads" / "bad.ogg"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_bytes(b"OggS not audio")
    with pytest.raises(ASRError, match="ffmpeg"):
        to_wav(bad)
    assert list(bad.parent.iterdir()) == [bad]


# ---------------------------------------------------------------- one interface


def test_transcribe_returns_text_and_deletes_wav(clip: Path) -> None:
    engine = FakeASR(name="gemini", text="ಹೊಲಿಗೆ ನೋವು")
    result = transcribe(clip, "kn", provider=engine)

    assert (result.provider, result.text, result.language) == ("gemini", "ಹೊಲಿಗೆ ನೋವು", "kn")
    assert not engine.calls[0].exists()  # WAV copy deleted
    assert clip.exists()  # the original upload is the caller's to delete


def test_no_speech_is_an_error(clip: Path) -> None:
    with pytest.raises(ASRError, match="no speech"):
        transcribe(clip, provider=FakeASR(text=""))


def test_provider_failure_is_an_error_and_wav_is_deleted(clip: Path) -> None:
    engine = FakeASR(error=ASRError("Gemini transcription failed"))
    with pytest.raises(ASRError, match="Gemini"):
        transcribe(clip, provider=engine)
    assert not engine.calls[0].exists()


# ---------------------------------------------------------------- retry


def test_with_retry_backs_off_then_succeeds() -> None:
    waits: list[float] = []
    calls = iter([ValueError("1"), ValueError("2"), "ok"])

    def fn() -> str:
        item = next(calls)
        if isinstance(item, Exception):
            raise item
        return item

    assert with_retry(fn, what="x", retry_on=(ValueError,), sleep=waits.append) == "ok"
    assert waits == [1.0, 2.0]


def test_with_retry_gives_up_with_named_error() -> None:
    def fn() -> None:
        raise ValueError("down")

    with pytest.raises(RetryError, match="thing failed after 3 attempts"):
        with_retry(fn, what="thing", sleep=lambda _: None)


# ---------------------------------------------------------------- Gemini audio


def test_gemini_sends_audio_and_maps_no_speech(
    monkeypatch: pytest.MonkeyPatch, clip: Path
) -> None:
    sent: list[HumanMessage] = []
    answers = iter(["ನಿನ್ನೆ ರಾತ್ರಿಯಿಂದ ಹೊಲಿಗೆ ನೋವು", "NO_SPEECH"])

    class Model:
        def invoke(self, messages: list[HumanMessage]) -> AIMessage:
            sent.append(messages[0])
            return AIMessage(content=next(answers))

    monkeypatch.setattr(asr, "get_chat_model", lambda **_: Model())
    wav = to_wav(clip)
    try:
        assert GeminiASR().transcribe(wav, "kn") == "ನಿನ್ನೆ ರಾತ್ರಿಯಿಂದ ಹೊಲಿಗೆ ನೋವು"
        assert GeminiASR().transcribe(wav, "kn") == ""
    finally:
        wav.unlink()
    prompt, audio = sent[0].content
    assert "Kannada" in prompt["text"] and "Do not translate" in prompt["text"]
    assert audio["type"] == "audio" and audio["mime_type"] == "audio/wav" and audio["base64"]


# ---------------------------------------------------------------- through the graph


def _post_clip(client: TestClient) -> None:
    r = client.post(
        "/simulator/send",
        data={"phone": LAKSHMI_PHONE},
        files={"audio": ("note.ogg", KANNADA_CLIP.read_bytes(), "audio/ogg")},
    )
    assert r.status_code == 202


def test_voice_note_reaches_timeline(
    client: TestClient, session: Session, fake_llm: FakeChatModel, fake_asr: FakeASR
) -> None:
    fake_llm.extraction = [
        ExtractedObservation(symptom="stitch pain", subject="mother", negated=False,
                             severity="moderate", confidence=0.9, quote="ಹೊಲಿಗೆ ತುಂಬಾ ನೋವಾಗುತ್ತಿದೆ"),
        ExtractedObservation(symptom="fever", subject="mother", negated=True,
                             severity="unknown", confidence=0.9, quote="ಜ್ವರ ಇಲ್ಲ"),
    ]  # fmt: skip
    fake_llm.agent_responses = [AIMessage(content="ನೋಟ್ ಮಾಡಿದ್ದೇನೆ.\n\nNoted.")]
    _post_clip(client)

    inbound = session.exec(select(Message).where(Message.direction == Direction.inbound)).one()
    assert inbound.media_type == "audio/ogg"
    assert inbound.body == fake_asr.text  # transcript saved as what she said

    stitch, fever = session.exec(select(Observation).order_by(col(Observation.id))).all()
    assert (stitch.symptom, stitch.message_id, stitch.negated) == ("stitch pain", inbound.id, False)
    assert (fever.symptom, fever.negated) == ("fever", True)

    # The agent saw her words, not the "[voice note]" placeholder.
    human = [m for m in fake_llm.agent_inputs[0] if isinstance(m, HumanMessage)]
    assert [m.content for m in human] == [fake_asr.text]

    # Audit records provider and length, never her words.
    entry = session.exec(select(AuditLog).where(AuditLog.action == "asr.transcribed")).one()
    assert entry.detail["provider"] == "fake" and fake_asr.text not in json.dumps(entry.detail)

    page = client.get("/timeline", params={"phone": LAKSHMI_PHONE}).text
    assert "stitch pain" in page and "🎤" in page
    assert list(get_settings().uploads_dir.iterdir()) == []  # audio and WAV deleted


def test_voice_command_word_is_a_command(
    client: TestClient, session: Session, fake_llm: FakeChatModel, fake_asr: FakeASR
) -> None:
    fake_asr.text = "Help"
    _post_clip(client)
    reply = session.exec(select(Message).where(Message.direction == Direction.outbound)).one()
    assert reply.body == replies.HELP
    assert fake_llm.extraction_calls == 0


def test_failed_transcription_sends_fixed_reply(
    client: TestClient, session: Session, fake_llm: FakeChatModel, fake_asr: FakeASR
) -> None:
    fake_asr.error = ASRError("Gemini transcription failed")
    _post_clip(client)
    reply = session.exec(select(Message).where(Message.direction == Direction.outbound)).one()
    assert reply.body == replies.VOICE_FAILED
    assert fake_llm.extraction_calls == 0 and fake_llm.agent_inputs == []
    assert session.exec(select(AuditLog).where(AuditLog.action == "asr.failed")).one()
    assert list(get_settings().uploads_dir.iterdir()) == []
