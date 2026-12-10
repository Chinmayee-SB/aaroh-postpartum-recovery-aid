from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.config import get_settings
from app.db import init_db, set_engine
from app.models import Mother
from data.synthetic.seed import seed_demo


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    """A fresh SQLite file per test; uploads go to a temp folder too."""
    monkeypatch.setattr(get_settings(), "uploads_dir", tmp_path / "uploads")
    eng = set_engine(f"sqlite:///{tmp_path / 'test.db'}")
    init_db()
    yield eng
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
