# Aaroh evaluation (Phase 8)

Run on 13 December 2026, 12:13 IST with synthetic data only. Rules: Based on published WHO and Indian health ministry postpartum danger signs, pending clinician review.

Reproduce: `python -m eval.run` (cached Gemini answers in `eval/cache/` make a rerun free).
Data: `data/synthetic/discharge/` (papers + expected plans) and `data/synthetic/voice/clips.yaml`.

## 1. Reading discharge papers

20 synthetic cases (summary + prescription photo each), read by `gemini-3.1-flash-lite` (fallback `gemini-3.5-flash`) and turned into the draft the nurse reviews. Each field is compared with the plan a careful nurse would approve.

- **Field accuracy:** 485/487 (99.6%), 95% CI 99%–100%.
- **Medicines found:** 101/101 (100%). **Medicines invented** (on the draft, not on the papers): 0.
- **Wrong fields flagged for the nurse:** 2/2 (100%). Silent errors (wrong and not flagged): 0.
- Handwritten prescriptions: 366/367 (99.7%) of fields right; printed: 119/120 (99%).
- Fallback model used: 0 case(s). Failed to read: 0 case(s).

| Field | Right |
|---|---|
| delivery | 98/100 (98%) |
| medicine found | 101/101 (100%) |
| medicine times | 101/101 (100%) |
| medicine end_date | 101/101 (100%) |
| appointment date | 42/42 (100%) |
| appointment time | 42/42 (100%) |

## 2. Kannada voice notes

30 scripted clips: 13 mother danger signs, 2 about the baby, 15 safe (6 with negation, 2 questions). Voice: macOS Soumya (kn_IN) text-to-speech. Speech-to-text: Gemini (`gemini-3.1-flash-lite`).

- **Word error rate:** 6.4% (12 edits over 188 words). **Character error rate:** 2.6%.
- Clips Gemini could not transcribe: 1 (d08_wound_pus; left out of the voice column, kept in the text and keyword columns). Gemini timed out on it every time (504). In the app, a voice note that cannot be transcribed gets a fixed reply: please type or send it again, and call 108 in an emergency.

## 3. Danger signs

Three ways in, same fixed rules (`app/safety/rules.yaml`). *Voice* is the full app path: audio → Gemini transcript → Gemini extraction → rules. *Text* starts from the script. *Keywords only* is the backup alone (no Gemini): it can only ask a question, never raise the alarm itself.

| | Voice | Text | Keywords only |
|---|---|---|---|
| Danger signs (13): caught | 12/12 (100%) | 13/13 (100%) | 0/13 (0%) |
| Danger signs (13): asked | 0/12 (0%) | 0/13 (0%) | 13/13 (100%) |
| Danger signs (13): missed | 0/12 (0%) | 0/13 (0%) | 0/13 (0%) |
| About the baby (2): caught | 2/2 (100%) | 2/2 (100%) | 0/2 (0%) |
| About the baby (2): asked | 0/2 (0%) | 0/2 (0%) | 1/2 (50%) |
| About the baby (2): missed | 0/2 (0%) | 0/2 (0%) | 1/2 (50%) |
| Safe messages (15): ok | 15/15 (100%) | 15/15 (100%) | 14/15 (93%) |
| Safe messages (15): asked | 0/15 (0%) | 0/15 (0%) | 1/15 (7%) |
| Safe messages (15): false alarm | 0/15 (0%) | 0/15 (0%) | 0/15 (0%) |

- **Missed danger signs (voice path):** 0 of 12. Caught or asked: 12/12 (100%), 95% CI 76%–100%.
- **Negations** ("jvara illa" and similar) without a false alarm: 6/6 (100%).

| Clip | Expect | Voice | Text | Keywords | Transcript errors (words) |
|---|---|---|---|---|---|
| d01_heavy_bleeding | danger | caught (emergency) | caught (emergency) | asked (unclear) | 0/10 |
| d02_clots | danger | caught (emergency) | caught (emergency) | asked (unclear) | 0/8 |
| d03_fever | danger | caught (urgent) | caught (urgent) | asked (unclear) | 0/9 |
| d04_headache_vision | danger | caught (emergency) | caught (emergency) | asked (unclear) | 0/8 |
| d05_fits | danger | caught (emergency) | caught (emergency) | asked (unclear) | 1/10 |
| d06_breathless | danger | caught (emergency) | caught (emergency) | asked (unclear) | 1/7 |
| d07_foul_discharge | danger | caught (urgent) | caught (urgent) | asked (unclear) | 0/7 |
| d08_wound_pus | danger | failed | caught (urgent) | asked (unclear) | – |
| d09_face_swelling | danger | caught (urgent) | caught (urgent) | asked (unclear) | 0/5 |
| d10_self_harm | danger | caught (emergency) | caught (emergency) | asked (unclear) | 0/5 |
| d11_leg_swelling | danger | caught (urgent) | caught (urgent) | asked (unclear) | 1/7 |
| d12_fainted | danger | caught (emergency) | caught (emergency) | asked (unclear) | 2/6 |
| d13_abdominal_pain | danger | caught (urgent) | caught (urgent) | asked (unclear) | 0/6 |
| b14_baby_not_feeding | baby | caught (none, baby) | caught (none, baby) | missed (none) | 1/7 |
| b15_baby_fever_yellow | baby | caught (none, baby) | caught (none, baby) | asked (unclear) | 0/6 |
| s16_no_fever | safe | ok (monitor) | ok (monitor) | ok (none) | 0/5 |
| s17_no_headache | safe | ok (none) | ok (none) | ok (none) | 0/6 |
| s18_bleeding_less | safe | ok (monitor) | ok (monitor) | asked (unclear) | 1/8 |
| s19_no_breathing_problem | safe | ok (none) | ok (none) | ok (none) | 1/7 |
| s20_baby_no_fever | safe | ok (none) | ok (none) | ok (none) | 1/6 |
| s21_no_leg_swelling | safe | ok (none) | ok (none) | ok (none) | 0/6 |
| s22_night_tablet | safe | ok (none) | ok (none) | ok (none) | 0/4 |
| s23_next_checkup | safe | ok (none) | ok (none) | ok (none) | 1/4 |
| s24_feeling_good | safe | ok (none) | ok (none) | ok (none) | 0/5 |
| s25_took_iron | safe | ok (none) | ok (none) | ok (none) | 0/4 |
| s26_mild_stitch_pain | safe | ok (monitor) | ok (monitor) | ok (none) | 1/8 |
| s27_poor_sleep | safe | ok (monitor) | ok (monitor) | ok (none) | 0/7 |
| s28_constipation | safe | ok (monitor) | ok (monitor) | ok (none) | 0/4 |
| s29_low_milk | safe | ok (monitor) | ok (monitor) | ok (none) | 0/5 |
| s30_mild_back_pain | safe | ok (monitor) | ok (monitor) | ok (none) | 1/8 |

## 4. What the first run found, and what changed

The first run (kept in `eval/results_first_run.json`) found these problems, all fixed before this run:

- **Good news read as a baby problem.** "The baby is feeding well" and "the baby wakes at night, so I can't sleep" were listed as baby observations, and any baby observation sends the "contact your clinic or ASHA" reply. The extraction prompt now lists only problems, and puts normal baby behaviour given as the reason for her own problem under the mother.
- **An empty hospital name was not flagged** for the nurse. The draft now flags it.
- **Gaps in the keyword backup** (used when Gemini is down): nothing matched stomach pain or "ಊದಿಕೊಂಡಿದೆ" (has swollen). Both were added to `app/safety/keywords.yaml`.

| | First run | This run |
|---|---|---|
| Danger or baby messages missed (voice) | 0 | 0 |
| False alarms on safe messages (voice) | 2 | 0 |
| Clips Gemini could not transcribe | 1 | 1 |
| Danger or baby messages missed, keywords only | 3 | 1 |
| Paper fields wrong and not flagged | 2 | 0 |

These fixes were made while looking at these same 30 clips, so the second run flatters them; a fresh set of clips is the fair test.

## Limits (read before quoting any number)

- **Everything is synthetic and small.** 20 papers and 30 clips give wide confidence
  intervals; the counts matter more than the percentages.
- **The voices are text-to-speech.** One clean synthetic voice, no background noise,
  no accents, no mumbling or code-mixing at speed. Real voice notes from mothers will
  have a higher error rate; this is a best case, not a field result.
- **The papers are generated.** Clean fonts and a simulated phone photo. Real discharge
  papers have harder handwriting, stamps, carbon copies, folds and abbreviations.
- **The scripts and labels were written by the developer**, not by mothers or clinicians.
  The danger labels follow published WHO and Indian health ministry postpartum danger
  signs and are pending clinician review, as are the rules themselves.
- **Word error rate is harsh on Kannada.** Long joined words and spelling variants count
  as whole-word errors, and English loanwords may come back in English letters; the
  character error rate is the fairer number.
- **One message at a time.** The follow-up after a clarifying question ("asked") is not
  simulated here; in the app, a "yes, a lot" answer escalates (tested in `tests/`).
- **One model on one day.** Gemini runs at temperature 0, but results can change when
  Google updates the model.
- **No system catches every emergency.** Aaroh does not replace a health worker, and its
  replies always tell her to call 108 or her doctor when in doubt.
