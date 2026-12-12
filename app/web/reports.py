"""GET /reports/{name}: a PDF already made (REPORT, SHARE, dashboard), opened from
the chat simulator and the dashboard. Only report file names are served."""

import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.config import get_settings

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
