# Handoff: end of Phase 0, start of Phase 1

Dec 10, 2026. Read `docs/CLAUDE.md` (rules and Decisions) and `docs/SCOPE.md` (full scope) first.

## Phase 0 status

**Passed (checked on this Mac):**

| Check | Result |
|---|---|
| `python3.12 --version` | Python 3.12.16 (Homebrew `python@3.12`) |
| `ffmpeg -version` | ffmpeg 9.1 |
| `cloudflared --version` | cloudflared 2026.12.0 |
| `pango` (WeasyPrint dependency) | 1.59.0 |
| Noto Sans Kannada font | `~/Library/Fonts/NotoSansKannada[wdth,wght].ttf` |
| Homebrew, git | already present (git 2.50.1) |

Note: `python3` on this Mac still points to the macOS built-in 3.9.6. Always create the venv with `python3.12 -m venv .venv`.

**Not done yet:**

- `.env` with keys (Gemini, Meta WhatsApp). Phase 1 does not need any keys.
- Git repo (`git init` is step 1 of Phase 1) and the GitHub remote.
- `gh` CLI is not installed (optional; only needed to create the GitHub repo from the terminal).

## Current files

```
CLAUDE.md          one line: @docs/CLAUDE.md (so Claude Code loads the rules)
docs/CLAUDE.md     project rules + Decisions section
docs/SCOPE.md      full scope, phases, risks
docs/HANDOFF.md    this file
```

## Phase 1: skeleton and chat simulator

**Done when:** typing `HELP` in the simulator lists the commands, `PAUSE` then `RESUME` changes her state (visible on the status badge), and `pytest -q` passes.

1. **Setup:** `git init`; `.gitignore` (`.env`, `.venv/`, `*.db`, `*.db-*`, `__pycache__/`, uploaded audio); `.env.example` with `GEMINI_API_KEY` and the `META_WA_*` / `META_APP_SECRET` names; venv with `python3.12`; pinned `requirements.txt` with only Phase 1 packages: fastapi, uvicorn[standard], sqlmodel, jinja2, python-multipart, pydantic-settings, pytest, httpx. LangGraph and Gemini packages come in Phase 2.
2. **`app/config.py`:** settings loaded from `.env` with pydantic-settings. All keys optional in Phase 1, so the app starts without them.
3. **`app/db.py` and `app/models.py`:** create every table from the scope now, so later phases need no migrations: Mother, Consent, CarePlan, Medication, Appointment, Message, Observation, Alert, AuditLog (a ShareLink table was dropped in Phase 7: sharing is a PDF she forwards). Mother has `phone` (unique), `name`, `language="kn"`, delivery details, `status` (`active` / `paused` / `stopped`), and reminder and check-in preferences. Turn on SQLite WAL mode.
4. **`app/channels/base.py`:** `IncomingMessage`, `OutgoingMessage`, and a `Channel` interface with `send()`. Build the webhook pattern in from the start: the inbound endpoint acknowledges immediately and runs `handle_incoming` as a background task; replies always go out through `Channel.send()`, never as the HTTP response. **`simulator_adapter.py`** implements `send()` by saving to the Message table; the simulator page refreshes the thread (HTMX polling) to show replies.
5. **`app/agent/commands.py`:** parse the six commands, case-insensitive and whitespace-tolerant. `PAUSE` sets `paused`; `RESUME` works only from `paused`; `STOP` sets `stopped` (only a fresh consent restarts, in Phase 6). `REPORT` and `SHARE` were added in Phase 7. Write every command to `audit_log`. Replies are in Kannada with English underneath. They must be checked by someone who reads Kannada well (see to-dos).
6. **`app/agent/graph.py`:** for now, a plain `handle_incoming(msg)` function: save the message, handle commands, and answer anything else with a short "noted" reply. Phase 2 replaces the fallback with the LangGraph conversation graph.
7. **`data/synthetic/seed.py`:** create Lakshmi (synthetic) with a **verified** care plan: C-section on Dec 8, 2026; iron-folic acid, calcium, a painkiller and an antibiotic with dose times; a stitch check on day 7 and the 6-week visit; warning signs.
8. **Simulator page (`/simulator`):** WhatsApp-style chat with Jinja2 and HTMX: a text box, an audio upload (save the file, reply "voice notes come in Phase 3", delete the file), and a status badge showing her current status.
9. **Tests (`tests/`):** command parsing (`help`, ` Pause `, unknown words); status changes for PAUSE → RESUME, RESUME when not paused, and STOP; one end-to-end test that posts HELP to the simulator endpoint and finds the command list in the saved outgoing message.
10. **Finish:** run `uvicorn app.main:app --reload --port 8000`, open `http://localhost:8000/simulator`, check the "done when" result together, then make the Phase 1 commit.

## Open to-dos (yours)

- [ ] Check the current Gemini Flash free-tier limits (requests per minute and per day) in AI Studio.
- [x] Create the Meta developer app, add your number to the WhatsApp test number's recipients, and put the `META_*` values in `.env`.
- [ ] Put all keys in `.env` yourself (never in chat).
- [ ] Get the Kannada replies checked by someone who reads Kannada well (after Phase 1 writes them).
- [x] 30 Kannada clips: made with the macOS Kannada voice (`data/synthetic/voice/`). Optional: record your own voice reading `clips.yaml` and save under the same names in `data/synthetic/voice/eval/`, then rerun `python -m eval.run --only voice`.
- [ ] Check the Kannada in `data/synthetic/voice/clips.yaml` (the eval scripts).
- [ ] Check the Kannada support texts at the end of `app/agent/replies.py` (call offer, voice script, 5 small steps). Then `python -m app.support.make_voice` to remake the voice note. Calm voice note now uses a person's recording (`data/synthetic/voice/mine/calm_voice.m4a`, gitignored); to replace it, `python -m app.support.make_voice <file>`.
