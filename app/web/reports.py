"""Files the chat simulator and dashboard open:
- GET /reports/{name}: a PDF already made (REPORT, SHARE, dashboard). Only report names.
- GET /support/{name}: the fixed calm voice note (app/support/): the OGG sent on WhatsApp
  or its M4A copy, which every browser can play. Only those two files."""

import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.config import get_settings
from app.support.mood import CALM_VOICE, CALM_VOICE_WEB

router = APIRouter()

_REPORT_NAME = re.compile(r"^[0-9a-f]{32}\.pdf$")
# Never cached, indexed, or leaked to other sites through the Referer header.
PRIVATE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
}


@router.get("/reports/{name}")
def saved_report(name: str) -> FileResponse:
    if not _REPORT_NAME.match(name):
        raise HTTPException(404)
    path = get_settings().reports_dir / name
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type="application/pdf", filename="Aaroh-report.pdf",
                        content_disposition_type="inline", headers=PRIVATE_HEADERS)  # fmt: skip


@router.get("/support/{name}")
def support_audio(name: str) -> FileResponse:
    files = {CALM_VOICE.name: (CALM_VOICE, "audio/ogg"), CALM_VOICE_WEB.name: (CALM_VOICE_WEB, "audio/mp4")}
    if name not in files or not files[name][0].is_file():
        raise HTTPException(404)
    path, mime = files[name]
    return FileResponse(path, media_type=mime)
