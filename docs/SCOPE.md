# Project scope: Aaroh, a postpartum WhatsApp companion

Dec 10, 2026 · @Bhar

## Overview

We are building a WhatsApp agent that turns a new mother's discharge papers into her personal recovery plan, understands her Kannada messages and voice notes at any time, and gives her doctor a clear summary before each check-up. It is entered in the Women's Health & Wellness track of InnovateHER: Girls Who Code. Submissions close Dec 13, 2026 at 5:00 PM EST (Dec 14, 3:30 AM IST).

**Central question:** how might technology help a new mother carry her hospital care plan home, and get the support she needs, without making her fill out forms or coordinate everything herself?

**The problem in one line:** the care plan stays at the hospital, and what the mother goes through at home never reaches her doctor in a usable form.

- About 1 in 5 Indian mothers experience postpartum depression, one of India's most underdiagnosed and untreated conditions (meta-analysis).
- India recommends postnatal checks at 48 hours, at 3 to 7 days, and by 42 days, but uptake remains low (PMC9764659). Only about 65% of women get one check within 2 days of birth (PMC9280461).
- A randomised trial in four Indian states found that a postpartum messaging service introduced at discharge improved recommended practices (WHO Bulletin). The WhatsApp channel is proven. What is missing is personalisation and a route back to the clinician.

## Users

| User | Role in the product |
|---|---|
| Mother (main user) | Example persona: Lakshmi, 24, Tumakuru district, C-section, speaks Kannada, basic Android phone. Talks to the agent on WhatsApp |
| Health worker (nurse or ASHA) | Verifies the plan extracted from discharge papers; sees alerts and summaries on a dashboard |
| Doctor | Receives the pre-visit report from the mother, with only the parts she chose to share |
| Trusted contacts | Family member or ASHA she chooses; receive safety alerts only |

The product does not diagnose, change medicines, or replace clinicians or emergency services.

## Scope

The MVP delivers one complete journey, working live: discharge papers become a verified plan, the mother talks to the agent on WhatsApp, and her doctor gets a report. Anything outside that journey is either shown as "Coming in v2" (visible but disabled) or left out entirely.

The journey that must work end to end:

1. A health worker photographs the discharge summary and prescription.
2. Gemini reads them into a structured plan: delivery details, risk factors, medicines, follow-ups, instructions, warning signs.
3. The health worker checks the plan side by side with the photo, corrects it and approves it. Nothing unverified reaches the mother.
4. The mother gets a consent message on WhatsApp, agrees, sets her preferences, and receives her plan summary in Kannada.
5. She gets a few reminders for medicines and follow-ups, timed to her own dates, plus optional check-ins.
6. She can message or send a Kannada voice note at any time. The agent understands it, answers from her plan, or logs it to her timeline.
7. Fixed safety rules catch danger signs and send immediate guidance, plus alerts to the people she chose.
8. Before a check-up, or when she types REPORT, she and her doctor (if she agreed) get a one-page summary.

| Feature | MVP status |
|---|---|
| Reading discharge photos with Gemini | Built |
| Health-worker verification screen | Built |
| Consent, sharing controls, commands (PAUSE, RESUME, STOP, REPORT, SHARE, HELP) | Built |
| Reminders and optional check-ins, at most 3 messages a day | Built |
| Conversational agent: questions, updates, voice notes, preferences | Built |
| Kannada speech-to-text (Gemini audio) | Built |
| Red-flag safety rules with clarifying questions | Built |
| One-page PDF report, and a doctor's copy with only the parts she chooses | Built |
| Health-worker dashboard | Built |
| WhatsApp through Meta's WhatsApp Cloud API, plus a built-in chat simulator | Built |
| Nurse voice note as a discharge input | Coming in v2 |
| Family "offer help" support circle | Coming in v2 |
| Kannada voice replies (text-to-speech) | Coming in v2 |
| Baby danger signs | Coming in v2 |
| Languages beyond Kannada | Coming in v2 |
| Offline mode for ASHAs | Coming in v2 |
| Hospital records and national health ID (ABHA) integration | Coming in v2 |

**Out of scope:** diagnosis, medicine changes, real patient data, payments, a native mobile app, multi-agent systems, and clinical validation. All demo data is synthetic.

## Agent and framework

We use one tool-calling agent inside a fixed LangGraph workflow, with Gemini as the model. This does not broaden the scope. The agent's tools are the same functions the product needs anyway (read the plan, log a symptom, change a setting); the agent only replaces a brittle intent classifier and a pile of reply templates.

**Why an agent is needed:** the mother can say anything, in any order, in mixed Kannada and English, by text or voice. "Which tablet at night?", "stitches hurt since morning", "can't come on the 14th" and "remind me at 9" each need a different action. Rules and templates cannot cover free speech; one model choosing among a small set of tools can.

**What it is not:** not multi-agent, not autonomous, and not a free medical chatbot. Safety rules, scheduling, verification and sharing are plain code that the model cannot skip.

| Option | What it is | Fit for this project |
|---|---|---|
| LangGraph (chosen) | Graph of steps with conditional routing, built-in memory and human-in-the-loop pauses | Maps directly onto our design: fixed steps plus one model step. Memory per mother (her phone number as the thread). A pause for nurse verification. Exports a graph picture for the write-up |
| Plain Gemini SDK (google-genai) loop | About 100 lines of our own code calling Gemini with function calling | Fewest dependencies. We would hand-build memory, routing and the verification pause |
| Google Agent Development Kit (ADK) | Google's own agent framework, Gemini-first | Capable, but organised around agent hierarchies we do not need; less control over fixed safety steps |

**Decision:** LangGraph, with langchain-google-genai for the Gemini model and a SQLite checkpointer for memory. Versions get pinned at install. Every step is a plain Python function, so if LangGraph causes trouble we can call the same functions in a simple loop without rewriting them.

**Conversation graph** (runs on every message she sends):

1. **Normalise:** voice note to text (Gemini audio); button taps to fixed values.
2. **Commands:** PAUSE, RESUME, STOP, REPORT, SHARE and HELP are handled by code and end the turn.
3. **Extract:** Gemini turns the text into structured observations (symptom, mother or baby, negated, severity, confidence).
4. **Safety rules:** fixed rules plus a keyword backup decide the level. Emergency or urgent sends the fixed safety reply and alerts, then ends. Unclear asks one clarifying question.
5. **Agent:** Gemini with tools answers from her verified plan, logs updates, changes settings, or notes a question for the doctor. It can loop through tools several times.
6. **Policy check:** blocks diagnosis or dose-change wording and enforces the message limit, then sends.

Commands and safety replies end the turn without the agent; only routine messages reach Gemini's tools.

**Discharge graph** (runs once per mother): read the photos with Gemini, then pause until a health worker approves the plan on the dashboard, then create her medicines, appointments and schedule, and send the consent message.

**Scheduler:** APScheduler decides when reminders and check-ins go out. It calls the conversation graph in a "proactive" mode so the agent words the message using her context.

## Architecture and tech stack

One Python (FastAPI) server runs everything: the WhatsApp webhook, the two LangGraph graphs, the scheduler, and the web pages for the dashboard and chat simulator. It runs on the laptop, reachable from Meta's WhatsApp webhook through a cloudflared tunnel.

| Part | Technology | Notes |
|---|---|---|
| Server | Python 3.11+, FastAPI, Uvicorn | One process |
| Agent workflow | LangGraph, langchain-google-genai | Conversation graph and discharge graph |
| Model | Gemini Flash (free tier, Google AI Studio key) | Reads photos, extracts observations, runs the agent. Free-tier data may be used by Google, so demo data is synthetic only |
| Kannada speech-to-text | Gemini audio transcription | Behind a small interface, so another engine can be swapped in |
| WhatsApp | Meta WhatsApp Cloud API (free test number) | Plus a built-in chat simulator that uses the same code |
| Audio | ffmpeg | WhatsApp voice notes (OGG) to WAV |
| Database | SQLite through SQLModel | Plus LangGraph's SQLite checkpointer for conversation memory |
| Scheduling | APScheduler | Reminders, check-ins, pre-visit reports |
| Reports | Jinja2 templates to PDF (WeasyPrint) | One-page summary |
| Dashboard and simulator | FastAPI, Jinja2, HTMX | No separate frontend framework |
| Tunnel | cloudflared quick tunnel | Public HTTPS address for the WhatsApp webhook |

**Data stored:** mothers (settings, delivery details), consents (who sees which categories, emergency contacts), care plans (draft or verified, who verified), medications, appointments, messages, observations (the timeline), alerts, and an audit log of every report, share and tool call.

**Safety design:**

- Gemini only describes what she said. Fixed Python rules, based on published WHO and Indian health ministry postpartum danger signs, decide the level: emergency, urgent, monitor or unclear.
- A keyword backup in Kannada, Kannada typed in English letters, and English runs on the raw text, so a missed extraction becomes "unclear" rather than silence.
- Negation ("no fever") and mother-versus-baby are handled; ambiguous messages get one clarifying question.
- A safety reply to her always goes out, even when she has paused messages. Alerts to others go only to contacts she named.
- The rules are labelled "based on published guidelines, pending clinician review". The product never claims to catch every emergency.

**Privacy defaults:** synthetic data only for the demo; audio deleted after transcription; discharge photos kept only until the plan is verified; API keys only in a local .env file that git ignores.

## Phases

Ten phases across four days, each ending in something that runs and can be shown. The chat simulator arrives first, so every later phase can be tested without WhatsApp; real WhatsApp joins in phase 6.

### Phase 0: Accounts and setup (Dec 10, morning, done by you)

- Gemini API key, a Meta developer app with the WhatsApp test number, GitHub repo, ffmpeg, cloudflared, Python 3.11+.
- **Done when:** keys sit in .env, and `ffmpeg -version` and `cloudflared --version` both work.

### Phase 1: Skeleton and chat simulator (Dec 10)

- FastAPI project, database tables, one synthetic mother with a seeded plan, WhatsApp-style simulator page (text and audio upload), command handling.
- **Done when:** typing HELP in the simulator lists the commands, and PAUSE then RESUME changes her state.

### Phase 2: Conversation graph and agent (Dec 10)

- LangGraph conversation graph, Gemini agent with the first tools (read plan, medicines, appointments, log observations, question for doctor, update preferences), observation extraction, memory per mother, timeline page.
- **Done when:** "which tablet at night?" is answered correctly from the seeded plan, and "stitches hurt since morning" appears on her timeline.

### Phase 3: Kannada voice (Dec 11, morning)

- ffmpeg conversion and Gemini speech-to-text behind one interface.
- **Done when:** a recorded Kannada voice clip in the simulator ends up as a correct timeline entry.

### Phase 4: Discharge graph and verification (Dec 11)

- Photo upload, Gemini reads the plan, graph pauses, side-by-side verification screen with uncertain fields highlighted, approval creates medicines and appointments.
- **Done when:** a synthetic discharge photo becomes an approved plan with the right medicines and dates.

### Phase 5: Safety engine (Dec 11, evening)

- Rules file, keyword file, negation and mother-versus-baby handling, clarifying questions, alerts to chosen contacts.
- **Done when:** "bleeding a lot" in Kannada triggers the emergency reply and an alert, and "no fever" triggers nothing.

### Phase 6: WhatsApp, onboarding and scheduler (Dec 12, morning)

- WhatsApp (Meta Cloud API) adapter with signature check, media download, cloudflared tunnel; consent and preference onboarding; reminders and check-ins with the 3-a-day limit.
- **Done when:** the full onboarding and a voice note work on your real phone.

### Phase 7: Report, sharing and dashboard (Dec 12, afternoon)

- One-page PDF report, REPORT command, SHARE sends a doctor's copy limited to the parts she picks, dashboard with red flags first and "Coming in v2" placeholders.
- **Done when:** REPORT on the phone returns the PDF, and the SHARE copy shows only what she picked.

### Phase 8: Synthetic data and evaluation (Dec 12, evening; recording clips can start earlier)

- 20 synthetic discharge summaries; 30 scripted Kannada clips (15 with danger signs, 15 safe, including negations and baby cases); scripts measuring field accuracy, word error rate (Gemini), and missed danger signs.
- **Done when:** eval/results.md holds real numbers and stated limits.

### Phase 9: Polish and submit (Dec 13)

- Bug fixes, README with setup, architecture, limits and AI acknowledgement; screenshots; 2 to 3 minute demo video; Devpost write-up.
- **Done when:** the project is submitted by the evening of Dec 13 IST, well before the 3:30 AM IST cutoff.

## How we'll work

The code lives in `~/Desktop/projects/pp-hackathon` on the MacBook Air, and Claude writes it there directly. Each phase follows the same loop: Claude builds and tests, you check the "done when" result in the simulator, then we commit.

**Working setup:** Claude Code runs locally on the Mac, inside the project folder, so it can read, write and run code there directly. No remote connection or cloud copy is needed. The GitHub repo is the backup and the submission link, and it receives a push at the end of each phase.

**Keys:** you type them into a local .env file yourself; they never go in chat. Claude provides a .env.example listing the names: `GEMINI_API_KEY`, `META_WA_TOKEN`, `META_WA_PHONE_NUMBER_ID`, `META_APP_SECRET`, `META_WA_VERIFY_TOKEN`. The .gitignore excludes .env.

**Environment:** a Python virtual environment in the project folder, with pinned versions in requirements.txt.

**Testing:**

- Automated tests (pytest) for the parts that must never be wrong: safety rules, negation, command parsing, the message limit, sharing permissions (only the parts she picked).
- The chat simulator for every conversational check, so WhatsApp problems never block progress.
- Real WhatsApp checks from phase 6 onward, from your phone.

**Git:** one commit at the end of each phase, pushed to your GitHub repo, so there is always a working version to fall back to.

**Daily rhythm:** each morning we confirm the day's phases; each evening we check every "done when" result and move anything unfinished to the cut list below.

## Risks and cut list

The biggest risks are external services (WhatsApp account rules) and time; each has a fallback that keeps the full journey demoable.

| Risk | Fallback |
|---|---|
| Kannada speech-to-text is inaccurate | Scripted demo clips, an honest word error rate, clarifying questions |
| Meta locks the new WhatsApp business account | The simulator runs the same code; request a review in WhatsApp Manager |
| Meta's temporary access token expires after 24 hours | Create a permanent system-user token before recording |
| WhatsApp 24-hour rule blocks scheduled messages | Demo inside the window; the simulator shows scheduled messages |
| Gemini free-tier rate limits | Cache results, small synthetic datasets, retry with backoff |
| LangGraph slows development | Steps are plain functions; call them in a simple loop instead |
| Discharge photo misread | Required human verification with uncertain fields highlighted |
| A danger sign is missed | Fixed rules plus keyword backup, escalate when unsure, honest disclaimer |
| Running out of time | Cut list below; the simulator-only path always shows the full journey |

**Cut in this order if behind:**

1. Automatic report before follow-ups (keep the REPORT command)
2. Slowing check-ins after repeated "good" replies
3. Human-review queue screen (keep the clarifying question)
4. Handwritten discharge samples (keep printed ones)
5. Real WhatsApp, only as a last resort
