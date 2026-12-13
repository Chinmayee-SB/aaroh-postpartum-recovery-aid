# Aaroh: a postpartum WhatsApp companion for Indian mothers

**Aaroh** helps a new mother carry her hospital care plan home and get support in her own language, on the app she already uses: WhatsApp.

A health worker photographs her discharge papers. Gemini reads them into a care plan, and the health worker checks and approves it. The mother then gets her plan, medicine reminders and optional check-ins in Kannada. She can type or send a voice note at any time. Fixed safety rules watch for danger signs. Before a check-up, she gets a one-page report and chooses which parts to share with her doctor.

Built solo for **InnovateHER: Girls Who Code** (Women's Health & Wellness track), Dec 10–13, 2026.

> **Not a medical device.** The safety rules are based on published WHO and Indian health ministry postpartum danger signs, pending clinician review. Aaroh does not diagnose, change medicines or replace a doctor or emergency services, and it does not catch every emergency. All data in this repo is synthetic.

## Why

- About 1 in 5 Indian mothers have postpartum depression, one of the most underdiagnosed conditions in India.
- India recommends postnatal checks at 48 hours, 3–7 days and 42 days, but only about 65% of women get even the first one.
- The care plan stays at the hospital. What the mother goes through at home rarely reaches her doctor in a usable form.
- Messaging at discharge already works: a randomised trial in four Indian states found that a postpartum messaging service improved recommended practices. What is missing is **her own plan** and a **route back to her doctor**.

## What it does

| For | What Aaroh does |
|---|---|
| **Health worker (nurse or ASHA)** | Photographs the discharge summary and prescription. Gemini drafts the plan: delivery, medicines with times, check-ups, warning signs. She checks it beside the photos, with unsure fields highlighted, and approves it. **Nothing unverified ever reaches the mother.** Her dashboard shows alerts, call requests and each mother's timeline. An emergency or urgent alert that nobody has opened moves to the top in red after 10 or 30 minutes, and she can message the mother straight from the alert. |
| **Mother** | Consents on WhatsApp, then gets her plan in Kannada (with English underneath), medicine reminders grouped morning and evening, and optional check-ins at a time she picks. She can ask "which tablet at night?" or send a Kannada voice note at any time. She has simple commands: `HELP`, `PAUSE`, `RESUME`, `STOP`, `REPORT`, `SHARE`. |
| **When something is wrong** | Danger signs get a fixed safety reply at once ("go to the hospital now, call 108"). Alerts go to the health worker and to contacts **she** chose. Unclear messages get one clarifying question. Low mood gets the Tele-MANAS 14416 helpline, an offer of a call ("send 1"), a calm Kannada voice note with two slow breaths, and one small step a day for five days. |
| **Doctor** | `REPORT` sends her a one-page PDF covering medicines, symptoms, mood, check-ups and her questions for the doctor. `SHARE` lets her pick parts by number. She gets a PDF with **only those parts** to forward to her doctor herself. The evening before a check-up she is reminded to take it along; the morning after, she is asked if she went. A missed visit alerts her health worker and is highlighted in red in every report. |

At most 3 messages a day are started by the service (safety replies don't count). Check-ins drop to every two days after 5 "good" replies in a row.

## Screenshots

| Verify the plan | Chat (simulator) | Danger sign | Report |
|---|---|---|---|
| ![Health worker checks the plan beside the photos, with unsure fields highlighted](docs/screenshots/1_verify.png) | ![A Kannada voice note answered from her verified plan](docs/screenshots/2_chat.png) | ![Dashboard: an emergency alert and an overdue urgent alert](docs/screenshots/3_safety.png) | ![Her one-page report with Kannada headings](docs/screenshots/4_report.png) |

Demo video: *link on the Devpost page*.

## How it works

```mermaid
flowchart LR
    P[Discharge photos] -->|Gemini vision| D[Draft plan]
    D --> V{Health worker<br/>verifies}
    V -->|approved| PL[(Verified plan)]
    PL --> S[Scheduler: reminders,<br/>check-ins, small steps]
    M[Mother on WhatsApp<br/>text or Kannada voice] --> G
    subgraph G[Conversation graph]
        direction LR
        N[Voice to text] --> C[Commands] --> A[Answers] --> E[Extract symptoms] --> R[Fixed safety rules] --> AG[Agent + tools] --> PO[Policy check]
    end
    PL --> AG
    R -->|emergency / urgent| SR[Fixed safety reply<br/>+ alerts to her contacts]
    PO --> OUT[Reply on WhatsApp]
    S --> OUT
    AG --> REP[PDF report: her parts only]
```

- **The model never decides how serious something is.** Gemini only *describes* what she said: `{symptom, mother or baby, negated, severity, confidence, quote}`. 30 fixed rules in [`app/safety/rules.yaml`](app/safety/rules.yaml) set the level (emergency, urgent, monitor or unclear).
- **Keyword backup.** Kannada, Kannada in English letters and English keywords run on the raw text. If a keyword matches but Gemini found nothing, she gets a question, never silence.
- **Negation and subject.** "jvara illa" (no fever) is not an alarm. A baby symptom gets a fixed "contact your clinic or ASHA" reply and a health-worker flag; baby danger-sign rules are v2.
- **The agent only answers from her verified plan.** It never diagnoses, changes a dose or says "nothing to worry about". Anything else is added to her questions for the doctor. Every tool call is audited.
- **Channel-agnostic core.** WhatsApp (Meta Cloud API) and the built-in chat simulator are two adapters over the same code, so the demo works even when WhatsApp doesn't.
- **Her data, her choice.** Alerts go only to contacts she picked. A report part she didn't choose is never read from the database. Voice notes are deleted after transcription, and discharge photos once the plan is verified.

**Stack:** Python 3.12, FastAPI, LangGraph (SQLite checkpointer for conversation memory), Gemini `gemini-3.1-flash-lite` at temperature 0 (`gemini-3.5-flash` fallback for papers), SQLModel/SQLite, APScheduler, Jinja2 + HTMX, WeasyPrint (shapes Kannada correctly in PDFs), ffmpeg, Meta WhatsApp Cloud API.

## Evaluation

Full results, method and limits: [`eval/results.md`](eval/results.md) (also shown in the app under **How we tested**). Everything is synthetic and small, so read the counts, not just the percentages.

| What | Result |
|---|---|
| Discharge papers (20 synthetic cases, mostly handwritten prescriptions) | 485/487 fields right; 101/101 medicines found, 0 invented; every wrong field was flagged for the nurse (0 silent errors) |
| Kannada speech-to-text (30 scripted clips, synthetic voice) | Word error rate 6.4%, character error rate 2.6%; 1 clip timed out at Gemini |
| Danger signs, full voice path | 12/12 caught (95% CI 76–100%), 0 missed |
| Safe messages, including 6 negations | 15/15 with no false alarm |

The first eval run found two false baby alarms, an unflagged missing hospital name and gaps in the keyword backup. All were fixed, and both runs are reported. The fixes were tuned on the same clips, so a fresh set of real voices is the fair test.

`pytest -q` runs 280 tests covering safety rules, negation, commands, the daily message limit, sharing permissions and more. The tests never call Gemini or WhatsApp.

## Run it

Needs macOS or Linux with Python 3.12, ffmpeg and pango (for WeasyPrint), plus the [Noto Sans Kannada](https://fonts.google.com/noto/specimen/Noto+Sans+Kannada) font.

```bash
brew install python@3.12 ffmpeg pango        # macOS
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                         # add GEMINI_API_KEY (free key from Google AI Studio)
uvicorn app.main:app --port 8000
```

Open http://localhost:8000:

1. **Dashboard → New discharge → Use these sample papers** (or upload a pair from [`data/synthetic/discharge/demo/`](data/synthetic/discharge/demo/)). Gemini reads the synthetic papers. Check the plan beside the photos and approve it.
2. **Simulator** (`/simulator`): reply `YES` to consent and set her preferences. Then try:
   - "ರಾತ್ರಿ ಯಾವ ಮಾತ್ರೆ?" (which tablet at night?)
   - "ತುಂಬಾ ರಕ್ತಸ್ರಾವ ಆಗ್ತಿದೆ" (heavy bleeding)
   - "ಯಾರೂ ಹೆಲ್ಪ್ ಮಾಡ್ತಿಲ್ಲ, ಅಳು ಬರ್ತಿದೆ" (no one helps me, I feel like crying)
   - a voice note with 🎙
   - `REPORT` and `SHARE`
3. **Dashboard → Demo: run reminders now** shows the scheduled messages for any time of day.

A synthetic mother, Lakshmi, with a verified plan, is created on first start. Reset with `python -m data.synthetic.seed --reset`. Add `--demo` for two more mothers with a week of history (resolved alerts with outcomes, a call request, a missed check-up, an overdue alert, report copies), built by the app's own code with no Gemini calls.

Optional extras:
- **WhatsApp:** add the `META_*` values to `.env` and run `cloudflared tunnel --url http://localhost:8000`. Then set `<tunnel URL>/webhooks/whatsapp` as the webhook in your Meta app.
- **Eval:** `python -m eval.run` rebuilds `eval/results.md` from cached Gemini answers, without using any quota.

## Limits

- **Synthetic data only.** It hasn't been tested with real mothers, real discharge papers or real voices. Real voice notes will be noisier than the synthetic clips.
- **The rules and all Kannada text need review.** A clinician needs to review the rules, and a fluent Kannada reader needs to review the Kannada text.
- **WhatsApp outside the 24-hour window** needs approved message templates. Until then, scheduled messages outside the window are held (and recorded).
- **Meta's test number** reaches only 5 verified phones, and the new business account was locked during the hackathon, so the demo uses the simulator. It runs the same code.
- **Production plans** (Bhashini speech-to-text, a WhatsApp business provider, hosting, doctor links) are in [`docs/PRODUCTION.md`](docs/PRODUCTION.md).

**Coming in v2** (shown disabled in the app):
- nurse voice-note input
- family support circle
- Kannada voice replies
- baby danger signs
- more languages
- offline mode for ASHAs
- ABHA integration

## AI acknowledgement

- **Gemini** (Google) runs inside the product. It reads discharge photos, transcribes Kannada voice notes, describes symptoms, and writes the agent's answers from her verified plan. It never sets alert levels and never writes the safety, support or consent messages, which are fixed text.
- **Claude Code** (Anthropic) was used as an AI pair programmer to write and test the code, the synthetic data generators and the eval, under the developer's direction and review. The developer made the product, safety and design decisions and tested it in the simulator.
- **The synthetic eval voices** are macOS text-to-speech (Kannada voice "Soumya"). The calm voice note is a human recording.

## Repo map

```
app/          FastAPI app: agent/ (graphs, tools), pipelines/ (speech, extraction, papers),
              safety/ (rules, keywords), scheduling/, reports/, support/ (low mood), web/
data/synthetic/   discharge papers + expected plans, demo papers, voice clip scripts, demo seed
eval/         evaluation code, cached Gemini answers, results.md
tests/        pytest suite
docs/         PRODUCTION.md (what changes for production), screenshots/
```
