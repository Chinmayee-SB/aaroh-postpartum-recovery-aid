"""GET /dashboard/evaluation: how Aaroh was tested, from eval/results.md (written by
`python -m eval.run`). Read on each request, so the page always matches the last run.

The renderer covers only what results.md uses: ## headings, paragraphs, "- " lists,
| tables |, **bold**, *italic* and `code`. Everything is HTML-escaped first.
"""

import html
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from markupsafe import Markup

from app.web.common import templates

RESULTS = Path(__file__).resolve().parents[2] / "eval" / "results.md"
LONG_TABLE = 12  # tables with more rows than this are folded

router = APIRouter(prefix="/dashboard")


def _inline(text: str) -> str:
    text = html.escape(text, quote=False)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    return re.sub(r"(?<![*\w])\*([^*]+)\*(?![*\w])", r"<em>\1</em>", text)


def _table(rows: list[str]) -> str:
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows if not re.fullmatch(r"[\s|:-]+", r)]
    head, body = cells[0], cells[1:]
    out = ["<div class='table-wrap'><table class='eval'><thead><tr>"]
    out += [f"<th>{_inline(c)}</th>" for c in head]
    out.append("</tr></thead><tbody>")
    for row in body:
        out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in row) + "</tr>")
    out.append("</tbody></table></div>")
    table = "".join(out)
    if len(body) > LONG_TABLE:
        return f"<details class='fold'><summary>Show all {len(body)} rows</summary>{table}</details>"
    return table


def render(markdown: str) -> list[dict[str, Any]]:
    """Sections of {title, html}; the text before the first ## is the intro."""
    sections: list[dict[str, Any]] = [{"title": None, "parts": []}]
    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("# "):
            i += 1
        elif line.startswith("## "):
            sections.append({"title": line[3:].strip(), "parts": []})
            i += 1
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(lines[i])
                i += 1
            sections[-1]["parts"].append(_table(rows))
        elif line.startswith("- "):
            items: list[str] = []
            while i < len(lines) and (lines[i].startswith("- ") or (lines[i].startswith("  ") and items)):
                if lines[i].startswith("- "):
                    items.append(lines[i][2:].strip())
                else:
                    items[-1] += " " + lines[i].strip()
                i += 1
            sections[-1]["parts"].append("<ul>" + "".join(f"<li>{_inline(t)}</li>" for t in items) + "</ul>")
        elif line.strip():
            para = []
            while i < len(lines) and lines[i].strip() and not lines[i].startswith(("#", "|", "- ")):
                para.append(lines[i].strip())
                i += 1
            sections[-1]["parts"].append(f"<p>{_inline(' '.join(para))}</p>")
        else:
            i += 1
    return [{"title": s["title"], "html": Markup("".join(s["parts"]))} for s in sections if s["parts"]]


def headline(markdown: str) -> list[dict[str, str]]:
    """The four numbers on top, found in the text (a card is left out if its line moved)."""

    def find(pattern: str) -> re.Match[str] | None:
        return re.search(pattern, markdown)

    cards = []
    if m := find(r"\*\*Field accuracy:\*\* (\d+)/(\d+) \(([\d.]+)%\)"):
        cards.append({"n": f"{m[3]}%", "l": "paper fields read right", "s": f"{m[1]} of {m[2]} fields, 20 discharge cases"})
    if m := find(r"\*\*Medicines found:\*\* (\d+)/(\d+).*?\*\*Medicines invented\*\*[^:]*: (\d+)"):
        cards.append({"n": m[3], "l": "medicines invented", "s": f"{m[1]} of {m[2]} medicines found"})
    if m := find(r"\*\*Missed danger signs \(voice path\):\*\* (\d+) of (\d+)"):
        cards.append({"n": f"{m[1]} of {m[2]}", "l": "danger signs missed", "s": "Kannada voice notes, full app path"})
    if m := find(r"\| Safe messages \((\d+)\): false alarm \| (\d+)/(\d+)"):
        cards.append({"n": f"{m[2]} of {m[3]}", "l": "false alarms", "s": "safe messages, incl. \"jvara illa\" (no fever)"})
    return cards


@router.get("/evaluation", response_class=HTMLResponse)
def evaluation(request: Request) -> HTMLResponse:
    text = RESULTS.read_text(encoding="utf-8") if RESULTS.exists() else ""
    run = re.search(r"Run on ([^.]+?) with", text)
    return templates.TemplateResponse(request, "dashboard/evaluation.html", {
        "cards": headline(text), "sections": render(text), "run_at": run[1] if run else None,
    })  # fmt: skip
