# Towards a production version

The hackathon build uses one free provider for each outside service: Gemini for
speech-to-text, and Meta's WhatsApp Cloud API test number for WhatsApp. This page
lists what we would change for a real deployment, and the options we looked at
but did not use. None of this is in the code.

## Speech-to-text (Kannada voice notes)

Today: Gemini audio transcription (`app/pipelines/asr.py`). Another engine only
needs a class with `name` and `transcribe(wav, language) -> str` (the
`SpeechToText` protocol); the rest of the app does not change.

| Option | Why consider it | Notes |
|---|---|---|
| Bhashini (Government of India, MeitY) | Built for Indian languages, including Kannada; government-backed | Needs registration and approval (ours did not arrive in time). Flow: a config call finds the Kannada ASR service, then a compute call sends base64 WAV |
| Google Cloud Speech-to-Text | Kannada (`kn-IN`) support, data-processing terms suited to health data | Paid, per minute of audio |
| AI4Bharat open models (e.g. IndicConformer) | Open-source Indian-language ASR; can run on our own server, so audio never leaves it | Needs a GPU server and our own hosting |

Before choosing, measure word error rate on the same scripted Kannada clips
(see `eval/`), and keep Gemini as a backup behind the same interface.

## WhatsApp

Today: Meta's free test number, which can message only up to 5 verified numbers,
with a temporary 24-hour access token.

For production:
- **Our own business number** on the WhatsApp Business Platform, after Meta
  business verification and an approved display name.
- **A permanent system-user access token** instead of the 24-hour token.
- **Approved message templates** (utility category) for reminders and check-ins
  sent more than 24 hours after her last message. Today those are held.
- **Pricing:** Meta charges per message for templates, and from October 2026 also
  for some messages inside the 24-hour window. Budget per mother per month.

Alternative: a WhatsApp business solution provider such as Twilio or Gupshup.
They handle number setup and templates for a fee. Twilio needs an upgraded
(paid) account: a trial account only sends pre-made templates, which is why we
did not use it. Any provider fits behind the same `Channel` interface
(`app/channels/base.py`); only a new adapter and webhook are needed.

## Hosting and data

- **Always-on server** with a fixed HTTPS address, instead of a laptop and a
  cloudflared quick tunnel whose URL changes on every restart.
- **PostgreSQL** instead of SQLite, with backups and encryption at rest.
- **Scheduler as its own worker** (one instance, or a database lock), so
  reminders never go out twice when the web server scales.
- **Secrets manager** instead of a `.env` file.
- **Paid Gemini tier** (or another model with health-data terms): free-tier data
  may be used by Google, which is why the demo uses synthetic data only.

## Sharing with her doctor

The demo sends her a PDF with only the parts she picked, and she forwards it
herself. Once the service has a fixed HTTPS address, a doctor link could do more:

- **Expiring link** with a random token, showing only her chosen parts, that
  stops working after a few days.
- **She can stop it at any time**, which a forwarded PDF cannot do.
- **Every view counted and audited**, so she can see when her doctor opened it.

## Clinical and safety

- Clinician review of the safety rules (`app/safety/rules.yaml`) and the Kannada
  wording, before any real mother uses the service.
- Baby danger-sign rules (v2), reviewed the same way.
- A named health worker on duty to receive alerts, with an escalation path if no
  one acknowledges an emergency alert.
