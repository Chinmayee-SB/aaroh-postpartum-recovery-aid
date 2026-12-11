"""Speech-to-text: ffmpeg conversion, provider fallback, Bhashini protocol, and the
voice-note path through the conversation graph. No test reaches a real service."""

import json
import shutil
import wave
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import SecretStr
from sqlmodel import Session, col, select

from app.agent import replies
from app.config import get_settings
from app.models import AuditLog, Direction, Message, Observation
from app.pipelines import asr
from app.pipelines.asr import ASRError, BhashiniASR, GeminiASR, to_wav, transcribe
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


def test_falls_back_to_next_provider_and_deletes_wav(clip: Path) -> None:
    broken = FakeASR(name="bhashini", error=ASRError("HTTP 503"))
    backup = FakeASR(name="gemini", text="ಹೊಲಿಗೆ ನೋವು")
    result = transcribe(clip, "kn", providers=[broken, backup])

    assert (result.provider, result.text, result.language) == ("gemini", "ಹೊಲಿಗೆ ನೋವು", "kn")
    assert len(broken.calls) == len(backup.calls) == 1
    assert not backup.calls[0].exists()  # WAV copy deleted
    assert clip.exists()  # the original upload is the caller's to delete


def test_skips_unavailable_provider(clip: Path) -> None:
    no_keys = FakeASR(name="bhashini", is_available=False)
    backup = FakeASR(name="gemini")
    assert transcribe(clip, providers=[no_keys, backup]).provider == "gemini"
    assert no_keys.calls == []


def test_no_speech_from_every_provider_is_an_error(clip: Path) -> None:
    with pytest.raises(ASRError, match="no speech"):
        transcribe(clip, providers=[FakeASR(name="a", text=""), FakeASR(name="b", text="")])


def test_no_provider_configured_is_an_error(clip: Path) -> None:
    with pytest.raises(ASRError, match="no speech-to-text provider"):
        transcribe(clip, providers=[FakeASR(is_available=False)])


def test_retry_error_counts_as_provider_failure(clip: Path) -> None:
    flaky = FakeASR(name="bhashini", error=RetryError("Bhashini ASR call failed after 3 attempts"))
    assert transcribe(clip, providers=[flaky, FakeASR(name="gemini")]).provider == "gemini"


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


# ---------------------------------------------------------------- Bhashini protocol

CONFIG_RESPONSE = {
    "pipelineResponseConfig": [
        {
            "taskType": "asr",
            "config": [
                {"serviceId": "hi-service", "language": {"sourceLanguage": "hi"}},
                {"serviceId": "kn-service", "language": {"sourceLanguage": "kn"}},
            ],
        }
    ],
    "pipelineInferenceAPIEndPoint": {
        "callbackUrl": "https://dhruva.example/inference",
        "inferenceApiKey": {"name": "Authorization", "value": "inference-key"},
    },
}


@pytest.fixture
def bhashini_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "bhashini_user_id", SecretStr("user-1"))
    monkeypatch.setattr(s, "bhashini_api_key", SecretStr("ulca-key"))
    monkeypatch.setattr("app.retry.time.sleep", lambda _: None)


def _bhashini(handler) -> BhashiniASR:  # type: ignore[no-untyped-def]
    return BhashiniASR(client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_bhashini_config_then_compute(bhashini_keys: None, clip: Path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "getModelsPipeline" in str(request.url):
            return httpx.Response(200, json=CONFIG_RESPONSE)
        return httpx.Response(
            200, json={"pipelineResponse": [{"taskType": "asr", "output": [{"source": " ಹೊಲಿಗೆ ನೋವು "}]}]}
        )

    stt = _bhashini(handler)
    assert stt.available()
    wav = to_wav(clip)
    try:
        assert stt.transcribe(wav, "kn") == "ಹೊಲಿಗೆ ನೋವು"
        assert stt.transcribe(wav, "kn") == "ಹೊಲಿಗೆ ನೋವು"
    finally:
        wav.unlink()

    config_call, compute_call, compute_again = seen  # config is fetched once, then cached
    assert config_call.headers["userID"] == "user-1"
    assert config_call.headers["ulcaApiKey"] == "ulca-key"
    config_body = json.loads(config_call.content)
    assert config_body["pipelineTasks"][0]["config"]["language"]["sourceLanguage"] == "kn"

    assert str(compute_call.url) == "https://dhruva.example/inference"
    assert compute_call.headers["Authorization"] == "inference-key"
    task = json.loads(compute_call.content)["pipelineTasks"][0]["config"]
    assert (task["serviceId"], task["audioFormat"], task["samplingRate"]) == ("kn-service", "wav", 16000)
    assert json.loads(compute_call.content)["inputData"]["audio"][0]["audioContent"]


def test_bhashini_retries_server_errors(bhashini_keys: None, clip: Path) -> None:
    compute_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal compute_calls
        if "getModelsPipeline" in str(request.url):
            return httpx.Response(200, json=CONFIG_RESPONSE)
        compute_calls += 1
        if compute_calls < 3:
            return httpx.Response(503)
        return httpx.Response(200, json={"taskType": "asr", "output": [{"source": "ಜ್ವರ ಇಲ್ಲ"}]})

    wav = to_wav(clip)
    try:
        assert _bhashini(handler).transcribe(wav, "kn") == "ಜ್ವರ ಇಲ್ಲ"
    finally:
        wav.unlink()
    assert compute_calls == 3


def test_bhashini_auth_error_is_not_retried(bhashini_keys: None, clip: Path) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401, json={"message": "invalid key"})

    wav = to_wav(clip)
    try:
        with pytest.raises(ASRError, match="HTTP 401"):
            _bhashini(handler).transcribe(wav, "kn")
    finally:
        wav.unlink()
    assert calls == 1


def test_bhashini_without_kannada_service(bhashini_keys: None, clip: Path) -> None:
    no_kn = {**CONFIG_RESPONSE, "pipelineResponseConfig": [
        {"taskType": "asr", "config": [{"serviceId": "hi", "language": {"sourceLanguage": "hi"}}]}
    ]}  # fmt: skip
    wav = to_wav(clip)
    try:
        with pytest.raises(ASRError, match="no ASR service for 'kn'"):
            _bhashini(lambda r: httpx.Response(200, json=no_kn)).transcribe(wav, "kn")
    finally:
        wav.unlink()


def test_bhashini_unavailable_without_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "bhashini_user_id", None)
    assert not BhashiniASR().available()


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
