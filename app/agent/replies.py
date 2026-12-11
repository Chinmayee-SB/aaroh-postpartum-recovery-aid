"""Fixed reply texts: Kannada first, English underneath.

TODO(review): every Kannada line here must be checked by someone who reads
Kannada well before the demo (see docs/HANDOFF.md to-dos).
"""


def bilingual(kn: str, en: str) -> str:
    return f"{kn}\n\n{en}"


HELP = bilingual(
    "ನೀವು ಈ ಪದಗಳನ್ನು ಕಳುಹಿಸಬಹುದು:\n"
    "HELP – ಈ ಪಟ್ಟಿ\n"
    "PAUSE – ಸಂದೇಶಗಳನ್ನು ತಾತ್ಕಾಲಿಕವಾಗಿ ನಿಲ್ಲಿಸಿ\n"
    "RESUME – ಸಂದೇಶಗಳನ್ನು ಮತ್ತೆ ಆರಂಭಿಸಿ\n"
    "STOP – ಎಲ್ಲಾ ಸಂದೇಶಗಳನ್ನು ನಿಲ್ಲಿಸಿ\n"
    "REPORT – ನಿಮ್ಮ ಆರೋಗ್ಯ ವರದಿ ಪಡೆಯಿರಿ\n"
    "SHARE – ವೈದ್ಯರು ಏನು ನೋಡಬಹುದು ಎಂದು ಆರಿಸಿ\n"
    "ನಿಮ್ಮ ಪ್ರಶ್ನೆಯನ್ನು ಯಾವಾಗ ಬೇಕಾದರೂ ಬರೆಯಬಹುದು.\n"
    "ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
    "You can send these words:\n"
    "HELP – this list\n"
    "PAUSE – pause messages for now\n"
    "RESUME – start messages again\n"
    "STOP – stop all messages\n"
    "REPORT – get your health summary\n"
    "SHARE – choose what your doctor can see\n"
    "You can also type a question any time.\n"
    "In an emergency, call 108.",
)

PAUSED = bilingual(
    "ಸರಿ, ಜ್ಞಾಪನೆಗಳು ಮತ್ತು ಆರೋಗ್ಯ ವಿಚಾರಣೆ ಸಂದೇಶಗಳನ್ನು ನಿಲ್ಲಿಸಲಾಗಿದೆ. "
    "ಮತ್ತೆ ಆರಂಭಿಸಲು RESUME ಎಂದು ಕಳುಹಿಸಿ. ನೀವು ಯಾವಾಗ ಬೇಕಾದರೂ ನನಗೆ ಬರೆಯಬಹುದು.",
    "OK, reminders and check-ins are paused. Send RESUME to start them again. "
    "You can still message me any time.",
)

ALREADY_PAUSED = bilingual(
    "ಸಂದೇಶಗಳು ಈಗಾಗಲೇ ನಿಲ್ಲಿಸಲಾಗಿದೆ. ಮತ್ತೆ ಆರಂಭಿಸಲು RESUME ಎಂದು ಕಳುಹಿಸಿ.",
    "Messages are already paused. Send RESUME to start them again.",
)

RESUMED = bilingual(
    "ಮತ್ತೆ ಸ್ವಾಗತ! ಜ್ಞಾಪನೆಗಳು ಮತ್ತು ಆರೋಗ್ಯ ವಿಚಾರಣೆ ಸಂದೇಶಗಳು ಮತ್ತೆ ಆರಂಭವಾಗಿವೆ.",
    "Welcome back! Reminders and check-ins are on again.",
)

ALREADY_ACTIVE = bilingual(
    "ನಿಮ್ಮ ಸಂದೇಶಗಳು ಈಗಾಗಲೇ ಚಾಲೂ ಇವೆ.",
    "Your messages are already on.",
)

STOPPED = bilingual(
    "ಸರಿ, ಇನ್ನು ಮುಂದೆ ನಾವು ಜ್ಞಾಪನೆ ಅಥವಾ ಆರೋಗ್ಯ ವಿಚಾರಣೆ ಸಂದೇಶಗಳನ್ನು ಕಳುಹಿಸುವುದಿಲ್ಲ. "
    "ಮತ್ತೆ ಆರಂಭಿಸಲು ನಿಮ್ಮ ಆಶಾ ಕಾರ್ಯಕರ್ತೆ ಅಥವಾ ಆಸ್ಪತ್ರೆಯನ್ನು ಸಂಪರ್ಕಿಸಿ. "
    "ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
    "OK, we will not send any more reminders or check-ins. "
    "To start again, contact your ASHA worker or hospital. "
    "In an emergency, call 108.",
)

IS_STOPPED = bilingual(
    "ನೀವು STOP ಕಳುಹಿಸಿದ್ದರಿಂದ ಸಂದೇಶಗಳು ನಿಂತಿವೆ. "
    "ಮತ್ತೆ ಆರಂಭಿಸಲು ನಿಮ್ಮ ಆಶಾ ಕಾರ್ಯಕರ್ತೆ ಅಥವಾ ಆಸ್ಪತ್ರೆಯನ್ನು ಸಂಪರ್ಕಿಸಿ.",
    "Messages are stopped because you sent STOP. "
    "To start again, contact your ASHA worker or hospital.",
)

NOT_STARTED = bilingual(
    "ನಿಮ್ಮ ಸಂದೇಶಗಳು ಇನ್ನೂ ಆರಂಭವಾಗಿಲ್ಲ. ಆರಂಭಿಸಲು ಒಪ್ಪಿಗೆ ಸಂದೇಶಕ್ಕೆ YES ಎಂದು ಉತ್ತರಿಸಿ. "
    "ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
    "Your messages have not started yet. To start, reply YES to the consent message. "
    "In an emergency, call 108.",
)


def consent_request(name: str, hospital: str | None) -> str:
    """First message after a health worker approves her plan (wording v1).
    Phase 6 handles her YES / NO reply."""
    where_kn = f"{hospital} ನಿಂದ " if hospital else ""
    where_en = f" from {hospital}" if hospital else ""
    return bilingual(
        f"ನಮಸ್ಕಾರ {name}, ನಾನು ಆರೋಹ್, {where_kn}ನಿಮ್ಮ ಹೆರಿಗೆಯ ನಂತರದ ಆರೈಕೆ ಸಹಾಯಕಿ. "
        "ನಿಮ್ಮ ಡಿಸ್ಚಾರ್ಜ್ ಯೋಜನೆಯನ್ನು ನರ್ಸ್ ಪರಿಶೀಲಿಸಿದ್ದಾರೆ. "
        "ನಾನು ಔಷಧಿ ಮತ್ತು ತಪಾಸಣೆಯ ಜ್ಞಾಪನೆಗಳನ್ನು ಕಳುಹಿಸಬಹುದು ಮತ್ತು ನಿಮ್ಮ ಯೋಜನೆಯ ಬಗ್ಗೆ ಪ್ರಶ್ನೆಗಳಿಗೆ ಉತ್ತರಿಸಬಹುದು. "
        "ನಾನು ವೈದ್ಯರಲ್ಲ. ಒಪ್ಪಿದರೆ YES ಎಂದು, ಬೇಡವಾದರೆ NO ಎಂದು ಉತ್ತರಿಸಿ. "
        "ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
        f"Hello {name}, I am Aaroh, your after-delivery care helper{where_en}. "
        "A nurse has checked your discharge plan. "
        "I can send you medicine and check-up reminders and answer questions about your plan. "
        "I am not a doctor. Reply YES to agree, or NO if you do not want this. "
        "In an emergency, call 108.",
    )


NOT_AVAILABLE_YET = bilingual(
    "ಈ ಸೌಲಭ್ಯ ಇನ್ನೂ ಲಭ್ಯವಿಲ್ಲ. ಶೀಘ್ರದಲ್ಲೇ ಬರಲಿದೆ.",
    "This is not available yet. It is coming soon.",
)

VOICE_FAILED = bilingual(
    "ಕ್ಷಮಿಸಿ, ನಿಮ್ಮ ಧ್ವನಿ ಸರಿಯಾಗಿ ಕೇಳಿಸಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಕಳುಹಿಸಿ ಅಥವಾ ಟೈಪ್ ಮಾಡಿ. "
    "ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
    "Sorry, I could not understand your voice note. Please send it again or type it. "
    "In an emergency, call 108.",
)

NOT_REGISTERED = bilingual(
    "ಈ ಸಂಖ್ಯೆ ಇನ್ನೂ ನೋಂದಣಿಯಾಗಿಲ್ಲ. ನಿಮ್ಮ ಆಶಾ ಕಾರ್ಯಕರ್ತೆ ಅಥವಾ ಆಸ್ಪತ್ರೆಯನ್ನು ಸಂಪರ್ಕಿಸಿ.",
    "This number is not registered yet. Please contact your ASHA worker or hospital.",
)

AGENT_UNAVAILABLE = bilingual(
    "ಕ್ಷಮಿಸಿ, ಈಗ ನಿಮ್ಮ ಸಂದೇಶಕ್ಕೆ ಉತ್ತರಿಸಲು ಆಗುತ್ತಿಲ್ಲ. ಸ್ವಲ್ಪ ಸಮಯದ ನಂತರ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ. "
    "ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
    "Sorry, I can't answer your message right now. Please try again in a little while. "
    "In an emergency, call 108.",
)

# Sent instead of an agent reply that the policy check blocked
# (diagnosis, dose change, or "nothing to worry about" wording).
POLICY_FALLBACK = bilingual(
    "ಈ ಬಗ್ಗೆ ನಾನು ಸಲಹೆ ನೀಡಲು ಸಾಧ್ಯವಿಲ್ಲ. ದಯವಿಟ್ಟು ನಿಮ್ಮ ವೈದ್ಯರು ಅಥವಾ ಆಶಾ ಕಾರ್ಯಕರ್ತೆಯನ್ನು ಕೇಳಿ. "
    "ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
    "I can't advise on this. Please ask your doctor or ASHA worker. "
    "In an emergency, call 108.",
)


# ---------------------------------------------------------------- safety (Phase 5)
# Fixed texts chosen by app/safety rules, never written by the model.
# They name the symptom she reported, never a diagnosis.


def _join(items: list[str]) -> str:
    return ", ".join(dict.fromkeys(items))  # keep order, drop repeats


def safety_emergency(labels_kn: list[str], labels_en: list[str], notified: list[str],
                     extra_kn: list[str], extra_en: list[str]) -> str:  # fmt: skip
    told_kn = f" ನಾವು {', '.join(notified)} ಅವರಿಗೂ ತಿಳಿಸಿದ್ದೇವೆ." if notified else ""
    told_en = f" We have also told {', '.join(notified)}." if notified else ""
    return bilingual(
        f"⚠️ ನೀವು ಹೇಳಿದ್ದು ({_join(labels_kn)}) ಅಪಾಯದ ಲಕ್ಷಣವಾಗಿರಬಹುದು. "
        f"ಈಗಲೇ 108 ಗೆ ಕರೆ ಮಾಡಿ ಅಥವಾ ಹತ್ತಿರದ ಆಸ್ಪತ್ರೆಗೆ ಹೋಗಿ. ಒಬ್ಬರೇ ಹೋಗಬೇಡಿ.{told_kn}"
        + "".join(f"\n{x}" for x in extra_kn),
        f"⚠️ What you described ({_join(labels_en)}) can be a danger sign. "
        f"Call 108 now or go to the nearest hospital. Do not go alone.{told_en}"
        + "".join(f"\n{x}" for x in extra_en),
    )


def safety_urgent(labels_kn: list[str], labels_en: list[str], notified: list[str],
                  extra_kn: list[str], extra_en: list[str]) -> str:  # fmt: skip
    told_kn = f" ನಾವು {', '.join(notified)} ಅವರಿಗೂ ತಿಳಿಸಿದ್ದೇವೆ." if notified else ""
    told_en = f" We have also told {', '.join(notified)}." if notified else ""
    return bilingual(
        f"ನೀವು ಹೇಳಿದ್ದನ್ನು ({_join(labels_kn)}) ಇಂದೇ ವೈದ್ಯರು ನೋಡಬೇಕು. "
        f"ದಯವಿಟ್ಟು ಇಂದೇ ನಿಮ್ಮ ವೈದ್ಯರು ಅಥವಾ ಆಶಾ ಕಾರ್ಯಕರ್ತೆಯನ್ನು ಸಂಪರ್ಕಿಸಿ, ಅಥವಾ ಆಸ್ಪತ್ರೆಗೆ ಹೋಗಿ. "
        f"ಹೆಚ್ಚಾದರೆ ತಕ್ಷಣ 108 ಗೆ ಕರೆ ಮಾಡಿ.{told_kn}"
        + "".join(f"\n{x}" for x in extra_kn),
        f"What you described ({_join(labels_en)}) needs a check today. "
        f"Please contact your doctor or ASHA worker today, or go to the hospital. "
        f"If it gets worse, call 108 at once.{told_en}"
        + "".join(f"\n{x}" for x in extra_en),
    )


def clarify(question_kn: str, question_en: str) -> str:
    return bilingual(
        f"{question_kn}\nಇದು ಈಗ ತುಂಬಾ ಜೋರಾಗಿದ್ದರೆ, ಉತ್ತರಕ್ಕಾಗಿ ಕಾಯಬೇಡಿ: 108 ಗೆ ಕರೆ ಮಾಡಿ.",
        f"{question_en}\nIf it is very bad right now, do not wait to reply: call 108.",
    )


BABY_CONCERN = bilingual(
    "ಮಗುವಿನ ಬಗ್ಗೆ ತಿಳಿಸಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದ. ದಯವಿಟ್ಟು ಇಂದೇ ನಿಮ್ಮ ಆಸ್ಪತ್ರೆ ಅಥವಾ ಆಶಾ ಕಾರ್ಯಕರ್ತೆಯನ್ನು ಸಂಪರ್ಕಿಸಿ. "
    "ನಿಮ್ಮ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತೆಗೂ ತಿಳಿಸಿದ್ದೇವೆ. ಮಗುವಿಗೆ ಉಸಿರಾಟದ ತೊಂದರೆ, ಫಿಟ್ಸ್, ಹಾಲು ಕುಡಿಯದಿರುವುದು ಅಥವಾ "
    "ತುಂಬಾ ಜ್ವರ / ತಣ್ಣಗಾಗಿದ್ದರೆ, ತಕ್ಷಣ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
    "Thank you for telling me about your baby. Please contact your hospital or ASHA worker today. "
    "We have also told your health worker. If the baby has trouble breathing, fits, will not feed, "
    "or is very hot or very cold, call 108 at once.",
)


def contact_alert(mother_name: str, labels_kn: list[str], labels_en: list[str], level: str, when: str) -> str:
    """To a contact she chose. Says only what she reported and what she was told."""
    if level == "emergency":
        told_kn, told_en = "ಈಗಲೇ 108 ಗೆ ಕರೆ ಮಾಡಲು", "call 108 now"
    else:
        told_kn, told_en = "ಇಂದೇ ವೈದ್ಯರನ್ನು ನೋಡಲು", "see a doctor today"
    return bilingual(
        f"ಆರೋಹ್ ಸುರಕ್ಷತಾ ಸಂದೇಶ: {mother_name} ಅವರು {when} ಕ್ಕೆ ({_join(labels_kn)}) ಬಗ್ಗೆ ತಿಳಿಸಿದರು. "
        f"ಅವರಿಗೆ {told_kn} ಹೇಳಲಾಗಿದೆ. ದಯವಿಟ್ಟು ಈಗಲೇ ಅವರನ್ನು ನೋಡಿಕೊಳ್ಳಿ.",
        f"Aaroh safety alert: {mother_name} reported {_join(labels_en)} at {when}. "
        f"She was told to {told_en}. Please check on her now.",
    )
