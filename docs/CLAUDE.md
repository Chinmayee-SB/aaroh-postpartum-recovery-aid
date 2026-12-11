# CLAUDE.md

## Project
**Aaroh**, a postpartum WhatsApp companion for Indian mothers, built solo for the InnovateHER: Girls Who Code hackathon on Devpost, Women's Health & Wellness track.
**Deadline:** Dec 13, 2026, 5:00 PM EST (Dec 14, 3:30 AM IST). Aim to submit by the evening of Dec 13 IST.

**What it does:** a health worker photographs the mother's discharge papers. Gemini reads them into a structured care plan, and a health worker verifies the plan. The mother then gets her plan, reminders and optional check-ins on WhatsApp. She can message or send Kannada voice notes at any time, and an agent understands them. Fixed safety rules catch danger signs. Before each check-up, she and her doctor (only if she consents) get a one-page report.

**Full scope and phases:** see `docs/SCOPE.md`. Work one phase at a time, and finish each phase's "done when" check before starting the next.

## Stack
- Python 3.11+, FastAPI, Uvicorn. One server process.
- LangGraph, with `langchain-google-genai` (Gemini Flash, free tier). The SQLite checkpointer holds conversation memory, with the mother's phone number as the thread ID.
- SQLite through SQLModel for app data.
- Kannada speech-to-text: Bhashini, with Gemini audio transcription as backup, behind one interface in `app/pipelines/asr.py`.
- WhatsApp: Twilio WhatsApp Sandbox. A built-in chat simulator page uses the same channel interface.
- APScheduler for reminders and check-ins; Jinja2 + WeasyPrint for PDF reports; Jinja2 + HTMX for the dashboard and simulator.
- ffmpeg converts WhatsApp voice notes (OGG/Opus) to WAV. cloudflared tunnels the local server for the Twilio webhook.

## Layout
```
app/
  main.py, config.py, db.py, models.py
  channels/    base.py, twilio_adapter.py, simulator_adapter.py
  agent/       graph.py (conversation graph), discharge_graph.py, tools.py, prompts.py, context.py
  pipelines/   asr.py, extract.py, discharge.py
  safety/      redflags.py, rules.yaml, keywords.yaml
  scheduling/  scheduler.py, policies.py
  reports/     report.py, templates/
  web/         templates/ (dashboard, verification, simulator)
data/synthetic/  eval/  tests/  docs/
```

## Commands
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
pytest -q
cloudflared tunnel --url http://localhost:8000
```

## Architecture rules
- **Conversation graph, in this order:** normalise (voice to text) → commands → extract observations → safety rules → agent (Gemini + tools, may loop) → policy check → send.
  - Commands (`HELP`, `PAUSE`, `RESUME`, `STOP`, `REPORT`, `SHARE`) are handled in code and end the turn.
  - An emergency or urgent result sends a fixed safety reply plus alerts, then ends the turn.
  - An unclear result asks one clarifying question.
- **Discharge graph:** read the photos with Gemini → `interrupt()` until a health worker approves the plan on the dashboard → create medicines and appointments → send the consent message.
- **Channel-agnostic core:** the core logic only sees `IncomingMessage` and `OutgoingMessage`. Twilio and the simulator are adapters.
- **Keep graph nodes as plain Python functions** so they can be called without LangGraph if needed.
- **Agent tools:** `get_care_plan`, `get_medications`, `get_appointments`, `get_timeline`, `log_observations`, `log_medication_taken`, `add_question_for_doctor`, `update_preferences`, `pause_resume`, `generate_report`, `manage_sharing`, `flag_for_health_worker`, `ask_clarification`.
  - Every tool call is written to `audit_log`.
  - `manage_sharing` always asks the mother to confirm first.

## Safety rules (never break these)
- **The model never decides alert levels.** Gemini only extracts `{symptom, subject: mother|baby|unclear, negated, severity, confidence, quote}`. Fixed rules in `app/safety/` set the level: EMERGENCY, URGENT, MONITOR or UNCLEAR.
- **A keyword backup** (Kannada, Kannada in English letters, English) runs on the raw transcript. If a keyword matches but extraction found nothing, the result is UNCLEAR, never "nothing found".
- **Handle negation** ("jvara illa" = "no fever") and **whether the symptom is about the mother or the baby**. When in doubt, escalate.
- **A safety reply to the mother always goes out,** even if she has paused messages. Alerts to others go only to contacts she chose.
- **The agent must never** diagnose, change a medicine or dose, or say a symptom is "nothing to worry about." It answers plan questions only from her **verified** plan. Otherwise it notes the question for her doctor.
- **Only `verified` care plans generate messages to the mother.** Unverified AI extraction is never sent.
- **Label the rules** as "based on published WHO and Indian health ministry postpartum danger signs, pending clinician review." Never claim the system catches every emergency.

## Messaging policy
- **Limit:** at most 3 service-started messages per day, safety messages excluded. Medicine reminders are grouped into morning and evening messages.
- **Check-ins are optional.** She sets the time and the frequency. After 5 "good" replies in a row, they drop to every 2 days. A "not good" reply brings them back to daily.
- **WhatsApp 24-hour rule:** free-form messages are allowed only within 24 hours of her last message. Outside that window, use the sandbox templates.

## Data and secrets
- **Synthetic data only.** No real patient records or voice recordings.
- **API keys live only in `.env`** (in `.gitignore`). Never print, log or commit them. Variable names:
  `GEMINI_API_KEY`, `BHASHINI_USER_ID`, `BHASHINI_API_KEY`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM`.
- Delete audio after transcription. Keep discharge photos only until the plan is verified.

## Conventions
- **Type hints everywhere.** Pydantic models for every Gemini structured output. Call Gemini with temperature 0 for extraction.
- **Wrap every external call** (Gemini, Bhashini, Twilio) in a retry with backoff and a clear error. The simulator must keep working if WhatsApp is down.
- **Tests (pytest) are required** for safety rules, negation, command parsing, the message limit and share-link permissions.
- **Use small, focused commits,** one per phase at minimum.
- **Features marked "Coming in v2"** appear in the UI as disabled and labelled. They must never be fake buttons that pretend to work:
  nurse voice-note input, family support circle, Kannada voice replies, baby danger signs, more languages, offline mode for ASHAs, ABHA integration.

## Decisions (agreed Dec 10, 2026)
Stack decisions:
1. **Twilio webhook replies immediately.** Twilio waits only 15 seconds. The webhook returns an empty response at once, does the work in the background, and sends the reply through Twilio's messaging API. This pattern lives in the channel layer from Phase 1: `Channel.send()` is always out-of-band, never the HTTP response.
2. **Gemini free-tier budget.** A routine message costs 2 to 4 Gemini calls (extraction plus agent tool steps). Check the current Flash limits in AI Studio, cache evaluation results, and avoid spending quota on reruns.
3. **PDFs use WeasyPrint** for correct Kannada shaping. It needs Homebrew `pango` and the Noto Sans Kannada font (both installed). Do not switch to a PDF library that cannot shape Kannada.
4. **LangGraph memory** uses `langgraph-checkpoint-sqlite` (a separate package), in its own database file, apart from the app database. SQLite write-ahead (WAL) mode is on for both.
5. **APScheduler pinned to 3.x** (4.x is a pre-release with a different API). Run uvicorn as a single process so jobs never run twice.
6. **The cloudflared quick-tunnel URL changes on every restart.** Paste the new URL into the Twilio Sandbox webhook setting each time.
7. **Python 3.12** (Homebrew `python@3.12`), not 3.13, for library wheel support. The project venv is built with `python3.12`.
8. **Gemini model is `gemini-3.1-flash-lite`** (set in `app/config.py`, override with `GEMINI_MODEL`). Newer Flash models (3.5-flash-lite, 3.6 to 3.8) ignore `temperature`, and since 2026-12-01 Google serves `gemini-2.5-flash` with `3.5-flash-lite`, which also ignores it; `app/llm.py` refuses any model that would drop temperature 0. `gemini-3.5-flash` honours temperature but its free tier is only 20 requests/day per model, so we use 3.1-flash-lite (free, own quota, faster). Her verified plan is put in the agent prompt so a plan question costs 2 calls (extraction + agent), not 3. Discharge paper reading (one call per discharge) falls back to `gemini-3.5-flash` if 3.1-flash-lite fails (e.g. 503 "high demand", seen on Dec 11); the plan records which model read it.

Product rules:
- **Baby symptoms:** baby danger-sign rules are v2. When extraction tags `subject: baby`, send a fixed "please contact your clinic or ASHA" reply and call `flag_for_health_worker`. There is no rules logic for babies.
- **STOP:** after `STOP`, only a fresh consent (Phase 6 onboarding) restarts messages. `RESUME` works only after `PAUSE`.
- **Command words:** the six commands are English words. Kannada equivalents are added in Phase 5, alongside the safety keywords.
