from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import Field
from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.agent.discharge_graph import get_discharge_graph
from app.agent.graph import get_graph
from app.agent.memory import get_checkpointer
from app.config import get_settings
from app.db import init_db, set_engine
from app.models import Mother
from app.pipelines.discharge import PapersReading
from app.pipelines.extract import ExtractedObservation, ExtractionResult
from data.synthetic.seed import seed_demo

# Synthetic Kannada clip (macOS "Soumya" voice): "stitches hurting a lot since last night, no fever"
KANNADA_CLIP = Path(__file__).resolve().parent.parent / "data" / "synthetic" / "voice" / "stitch_pain_no_fever.ogg"


class FakeChatModel(BaseChatModel):
    """Stands in for Gemini. Plays back scripted agent replies and extraction results.

    Any agent call beyond the script fails the test, so tests prove which paths
    do (and do not) reach the model.
    """

    agent_responses: list[AIMessage] = Field(default_factory=list)
    extraction: list[ExtractedObservation] = Field(default_factory=list)
    fail_agent: bool = False
    fail_extraction: bool = False
    papers: PapersReading | None = None  # what "Gemini" reads from discharge photos
    fail_papers: bool = False
    papers_inputs: list[Any] = Field(default_factory=list)
    agent_inputs: list[list[BaseMessage]] = Field(default_factory=list)
    extraction_calls: int = 0
    extraction_inputs: list[Any] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "fake-gemini"

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        if self.fail_agent:
            raise RuntimeError("fake Gemini outage")
        self.agent_inputs.append(list(messages))
        if not self.agent_responses:
            raise AssertionError("Unexpected agent call: no scripted response left")
        return ChatResult(generations=[ChatGeneration(message=self.agent_responses.pop(0))])

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FakeChatModel":  # type: ignore[override]
        return self

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable:  # type: ignore[override]
        if schema is PapersReading:
            return RunnableLambda(self._read_papers)

        def run(messages: Any) -> ExtractionResult:
            self.extraction_calls += 1
            self.extraction_inputs.append(messages)
            if self.fail_extraction:
                raise RuntimeError("fake extraction outage")
            return ExtractionResult(observations=list(self.extraction))

        return RunnableLambda(run)


    def _read_papers(self, messages: Any) -> PapersReading:
        self.papers_inputs.append(messages)
        if self.fail_papers:
            raise RuntimeError("503 UNAVAILABLE fake: model is experiencing high demand")
        if self.papers is None:
            raise AssertionError("Unexpected discharge reading: no scripted PapersReading")
        return self.papers


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> FakeChatModel:
    """Every test uses the fake; no test can reach real Gemini."""
    fake = FakeChatModel()
    factory = lambda **_: fake  # noqa: E731
    monkeypatch.setattr("app.pipelines.extract.get_chat_model", factory)
    monkeypatch.setattr("app.agent.graph.get_chat_model", factory)
    monkeypatch.setattr("app.pipelines.discharge.get_chat_model", factory)
    return fake


@dataclass
class FakeASR:
    """Stands in for Gemini speech-to-text."""

    name: str = "fake"
    text: str = "ನಿನ್ನೆ ರಾತ್ರಿಯಿಂದ ಹೊಲಿಗೆ ತುಂಬಾ ನೋವಾಗುತ್ತಿದೆ, ಜ್ವರ ಇಲ್ಲ"
    error: Exception | None = None
    calls: list[Path] = field(default_factory=list)

    def transcribe(self, wav: Path, language: str) -> str:
        self.calls.append(wav)
        assert wav.exists() and wav.suffix == ".wav"
        if self.error:
            raise self.error
        return self.text


@pytest.fixture(autouse=True)
def fake_asr(monkeypatch: pytest.MonkeyPatch) -> FakeASR:
    """Every test uses the fake; no test can reach Gemini audio."""
    fake = FakeASR()
    monkeypatch.setattr("app.pipelines.asr.default_provider", lambda: fake)
    return fake


@pytest.fixture(autouse=True)
def no_real_whatsapp(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test may reach WhatsApp (Meta's Graph API). Tests that send patch
    `WhatsAppChannel._post` again with a fake (the `whatsapp` fixture)."""
    from app.channels.whatsapp import WhatsAppChannel

    def blocked(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("A test tried to call the real WhatsApp API")

    monkeypatch.setattr(WhatsAppChannel, "_post", blocked)
    monkeypatch.setattr(WhatsAppChannel, "_upload", blocked)
    monkeypatch.setattr("app.web.whatsapp_webhook.download_media", blocked)


WA_APP_SECRET = "test-app-secret"
WA_VERIFY_WORD = "test-verify-word"


@pytest.fixture
def whatsapp(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Fake WhatsApp sends (Graph API payloads collected here) and test webhook secrets."""
    from pydantic import SecretStr

    from app.channels.whatsapp import WhatsAppChannel

    sent: list[dict[str, Any]] = []

    def post(self: WhatsAppChannel, payload: dict[str, Any]) -> str:
        sent.append(payload)
        return f"wamid.fake{len(sent)}"

    def upload(self: WhatsAppChannel, path: Path, mime: str = "application/pdf") -> str:
        assert path.exists() and path.suffix in (".pdf", ".ogg")
        sent.append({"uploaded": path.name, "mime": mime})
        return "media-fake"

    settings = get_settings()
    monkeypatch.setattr(WhatsAppChannel, "_post", post)
    monkeypatch.setattr(WhatsAppChannel, "_upload", upload)
    monkeypatch.setattr(settings, "meta_app_secret", SecretStr(WA_APP_SECRET))
    monkeypatch.setattr(settings, "meta_wa_verify_token", SecretStr(WA_VERIFY_WORD))
    return sent


def _clear_graph_caches() -> None:
    get_graph.cache_clear()
    get_discharge_graph.cache_clear()
    get_checkpointer.cache_clear()


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    """Fresh app DB, memory DB and uploads folder per test."""
    settings = get_settings()
    monkeypatch.setattr(settings, "uploads_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "memory_db_path", tmp_path / "memory.db")
    monkeypatch.setattr(settings, "reports_dir", tmp_path / "reports")
    monkeypatch.setattr(settings, "scheduler_enabled", False)  # tests call scheduler.tick() directly
    _clear_graph_caches()
    eng = set_engine(f"sqlite:///{tmp_path / 'test.db'}")
    init_db()
    yield eng
    _clear_graph_caches()
    eng.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine) as s:
        yield s


@pytest.fixture
def lakshmi(session: Session) -> Mother:
    return seed_demo(session)


@pytest.fixture
def client(engine: Engine) -> Iterator[TestClient]:
    from app.main import app

    with TestClient(app) as c:  # runs lifespan: creates tables and seeds Lakshmi
        yield c
