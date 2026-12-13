"""FastAPI app. Run as a single process: uvicorn app.main:app --port 8000"""

import logging
from pathlib import Path
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session

from app.config import get_settings
from app.db import get_engine, init_db
from app.scheduling import scheduler
from app.web.dashboard import router as dashboard_router
from app.web.evaluation import router as evaluation_router
from app.web.reports import router as reports_router
from app.web.simulator import router as simulator_router
from app.web.simulator import timeline_router
from app.web.whatsapp_webhook import router as whatsapp_router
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
    if get_settings().scheduler_enabled:
        scheduler.start()  # reminders + check-ins, every minute
    try:
        yield
    finally:
        scheduler.stop()


app = FastAPI(title="Aaroh", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "web" / "static"), name="static")
app.include_router(dashboard_router)
app.include_router(evaluation_router)
app.include_router(simulator_router)
app.include_router(whatsapp_router)
app.include_router(timeline_router)
app.include_router(reports_router)


@app.get("/", include_in_schema=False)
def index() -> RedirectResponse:
    return RedirectResponse("/dashboard")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
