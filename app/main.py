"""FastAPI app. Run as a single process: uvicorn app.main:app --port 8000"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from app.config import get_settings
from app.db import get_engine, init_db
from app.web.dashboard import router as dashboard_router
from app.web.simulator import router as simulator_router
from app.web.simulator import timeline_router
from data.synthetic.seed import seed_demo

# Show our own app.* logs (timings, failures) next to uvicorn's.
logging.getLogger("app").setLevel(logging.INFO)
if not logging.getLogger("app").handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
    logging.getLogger("app").addHandler(_handler)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    get_settings().uploads_dir.mkdir(parents=True, exist_ok=True)
    with Session(get_engine()) as session:
        seed_demo(session)  # synthetic Lakshmi; no-op if she already exists
    yield


app = FastAPI(title="Aaroh", lifespan=lifespan)
app.include_router(dashboard_router)
app.include_router(simulator_router)
app.include_router(timeline_router)


@app.get("/", include_in_schema=False)
def index() -> RedirectResponse:
    return RedirectResponse("/dashboard")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
