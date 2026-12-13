"""Fixed reply texts: Kannada first, English underneath.

TODO(review): every Kannada line here must be checked by someone who reads
Kannada well before real use.
"""


from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Reply:
    """A reply text, with a PDF attached when there is one (REPORT, SHARE)."""

    text: str
    document: Path | None = None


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


CONSENT_VERSION = "v2"  # v2 (Dec 13): says her health worker sees what she tells Aaroh, her doctor only what she shares


def consent_request(name: str, hospital: str | None) -> str:
    """First message after a health worker approves her plan (wording CONSENT_VERSION).
    Phase 6 handles her YES / NO reply. Kannada pending review by a fluent reader."""
    where_kn = f"{hospital} ನಿಂದ " if hospital else ""
    where_en = f" from {hospital}" if hospital else ""
    return bilingual(
        f"ನಮಸ್ಕಾರ {name}, ನಾನು ಆರೋಹ್, {where_kn}ನಿಮ್ಮ ಹೆರಿಗೆಯ ನಂತರದ ಆರೈಕೆ ಸಹಾಯಕಿ. "
        "ನಿಮ್ಮ ಡಿಸ್ಚಾರ್ಜ್ ಯೋಜನೆಯನ್ನು ನರ್ಸ್ ಪರಿಶೀಲಿಸಿದ್ದಾರೆ. "
        "ನಾನು ಔಷಧಿ ಮತ್ತು ತಪಾಸಣೆಯ ಜ್ಞಾಪನೆಗಳನ್ನು ಕಳುಹಿಸಬಹುದು ಮತ್ತು ನಿಮ್ಮ ಯೋಜನೆಯ ಬಗ್ಗೆ ಪ್ರಶ್ನೆಗಳಿಗೆ ಉತ್ತರಿಸಬಹುದು. "
        "ನೀವು ನನಗೆ ಹೇಳುವುದನ್ನು ನಿಮ್ಮ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತೆ ನೋಡಬಹುದು, ಇದರಿಂದ ಅವರು ನಿಮಗೆ ಸಹಾಯ ಮಾಡಬಹುದು. "
        "ನಿಮ್ಮ ವೈದ್ಯರು ನೀವು SHARE ಮೂಲಕ ಕಳುಹಿಸಲು ಆರಿಸಿದ್ದನ್ನು ಮಾತ್ರ ನೋಡುತ್ತಾರೆ. "
        "ನಾನು ವೈದ್ಯರಲ್ಲ. ಒಪ್ಪಿದರೆ YES ಎಂದು, ಬೇಡವಾದರೆ NO ಎಂದು ಉತ್ತರಿಸಿ. "
        "ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
        f"Hello {name}, I am Aaroh, your after-delivery care helper{where_en}. "
        "A nurse has checked your discharge plan. "
        "I can send you medicine and check-up reminders and answer questions about your plan. "
        "Your health worker can see what you tell me, so they can help you. "
        "Your doctor sees only what you choose to send with SHARE. "
        "I am not a doctor. Reply YES to agree, or NO if you do not want this. "
        "In an emergency, call 108.",
    )


MEDIA_NOT_SUPPORTED = bilingual(
    "ಕ್ಷಮಿಸಿ, ನಾನು ಸಂದೇಶಗಳು ಮತ್ತು ಧ್ವನಿ ಸಂದೇಶಗಳನ್ನು ಮಾತ್ರ ಓದಬಲ್ಲೆ. ದಯವಿಟ್ಟು ಟೈಪ್ ಮಾಡಿ ಅಥವಾ ಧ್ವನಿ ಸಂದೇಶ ಕಳುಹಿಸಿ. "
    "ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
    "Sorry, I can only read text and voice notes. Please type or send a voice note. "
    "In an emergency, call 108.",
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


# ---------------------------------------------------------------- onboarding (Phase 6)

ASK_REMINDER_TIMES = bilingual(
    "ಧನ್ಯವಾದ! ಔಷಧಿ ಜ್ಞಾಪನೆಗಳು ಯಾವಾಗ ಬೇಕು?\n1 – ಬೆಳಿಗ್ಗೆ 7 ಮತ್ತು ಸಂಜೆ 7\n2 – ಬೆಳಿಗ್ಗೆ 8 ಮತ್ತು ರಾತ್ರಿ 8\n3 – ಬೆಳಿಗ್ಗೆ 9 ಮತ್ತು ರಾತ್ರಿ 9\n"
    "1, 2 ಅಥವಾ 3 ಎಂದು ಉತ್ತರಿಸಿ.",
    "Thank you! When should I send medicine reminders?\n1 – 7 AM and 7 PM\n2 – 8 AM and 8 PM\n3 – 9 AM and 9 PM\n"
    "Reply 1, 2 or 3.",
)

ASK_CHECKINS = bilingual(
    "ಸರಿ. ದಿನಕ್ಕೊಮ್ಮೆ \"ನೀವು ಹೇಗಿದ್ದೀರಿ?\" ಎಂದು ಕೇಳಲೇ? ಇದು ಐಚ್ಛಿಕ.\n1 – ಹೌದು, ಸಂಜೆ 6 ಕ್ಕೆ\n2 – ಹೌದು, ಬೆಳಿಗ್ಗೆ 10 ಕ್ಕೆ\n3 – ಬೇಡ",
    "OK. Shall I ask \"how are you feeling?\" once a day? This is optional.\n1 – Yes, at 6 PM\n2 – Yes, at 10 AM\n3 – No, thanks",
)

ASK_CONTACT = bilingual(
    "ನೀವು ಅಪಾಯದ ಲಕ್ಷಣ ತಿಳಿಸಿದರೆ ನಾವು ಯಾರಿಗೆ ತಿಳಿಸಬೇಕು? ಅವರ ಹೆಸರು ಮತ್ತು ಫೋನ್ ಸಂಖ್ಯೆ ಕಳುಹಿಸಿ "
    "(ಉದಾ: Ravi 98450 12345), ಅಥವಾ ಯಾರಿಗೂ ಬೇಡವಾದರೆ SKIP.",
    "If you report a danger sign, who should we tell? Send their name and phone number "
    "(e.g. Ravi 98450 12345), or SKIP if you do not want anyone told.",
)

CONTACT_NUMBER_UNCLEAR = bilingual(
    "ಈ ಫೋನ್ ಸಂಖ್ಯೆ ಸರಿಯಾಗಿ ಕಾಣುತ್ತಿಲ್ಲ. ಹೆಸರು ಮತ್ತು 10 ಅಂಕಿಯ ಫೋನ್ ಸಂಖ್ಯೆ ಕಳುಹಿಸಿ "
    "(ಉದಾ: Ravi 98450 12345), ಅಥವಾ ಯಾರಿಗೂ ಬೇಡವಾದರೆ SKIP.",
    "That phone number does not look right. Send their name and 10-digit phone number "
    "(e.g. Ravi 98450 12345), or SKIP if you do not want anyone told.",
)

ASK_CONSENT_AGAIN = bilingual(
    "ಸಂದೇಶಗಳನ್ನು ಪ್ರಾರಂಭಿಸಲು YES ಎಂದು, ಬೇಡವಾದರೆ NO ಎಂದು ಉತ್ತರಿಸಿ.",
    "To start messages, reply YES. If you do not want them, reply NO.",
)

CONSENT_DECLINED = bilingual(
    "ಸರಿ, ನಾವು ಯಾವುದೇ ಸಂದೇಶ ಕಳುಹಿಸುವುದಿಲ್ಲ. ಮನಸ್ಸು ಬದಲಾದರೆ ನಿಮ್ಮ ಆಶಾ ಕಾರ್ಯಕರ್ತೆ ಅಥವಾ ಆಸ್ಪತ್ರೆಗೆ ತಿಳಿಸಿ. "
    "ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
    "OK, we will not send you any messages. If you change your mind, tell your ASHA worker or hospital. "
    "In an emergency, call 108.",
)

CHECKIN_QUESTION = bilingual(
    "ನಮಸ್ಕಾರ {name}, ಇಂದು ನೀವು ಹೇಗಿದ್ದೀರಿ?\n1 – ಚೆನ್ನಾಗಿದ್ದೇನೆ\n2 – ಅಷ್ಟು ಚೆನ್ನಾಗಿಲ್ಲ\nಅಥವಾ ನಿಮ್ಮ ಮಾತಿನಲ್ಲಿ / ಧ್ವನಿ ಸಂದೇಶದಲ್ಲಿ ತಿಳಿಸಿ.",
    "Hello {name}, how are you feeling today?\n1 – Good\n2 – Not so good\nOr tell me in your own words or a voice note.",
)

CHECKIN_GOOD = bilingual("ಕೇಳಿ ಸಂತೋಷವಾಯಿತು! ಚೆನ್ನಾಗಿ ವಿಶ್ರಾಂತಿ ಪಡೆಯಿರಿ.", "Glad to hear it! Rest well.")

CHECKIN_GOOD_LESS_OFTEN = bilingual(
    "ಕೇಳಿ ಸಂತೋಷವಾಯಿತು! ನೀವು ಸತತವಾಗಿ ಚೆನ್ನಾಗಿದ್ದೀರಿ, ಹಾಗಾಗಿ ಇನ್ನು ಎರಡು ದಿನಕ್ಕೊಮ್ಮೆ ಕೇಳುತ್ತೇನೆ.",
    "Glad to hear it! You have been well for a while, so I will now ask every 2 days.",
)

CHECKIN_NOT_GOOD = bilingual(
    "ಕೇಳಿ ಬೇಸರವಾಯಿತು. ಏನು ತೊಂದರೆಯಾಗುತ್ತಿದೆ? ಬರೆಯಿರಿ ಅಥವಾ ಧ್ವನಿ ಸಂದೇಶ ಕಳುಹಿಸಿ. "
    "ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
    "I am sorry to hear that. What is troubling you? Type it or send a voice note. "
    "In an emergency, call 108.",
)


# ---------------------------------------------------------------- report and sharing (Phase 7)

REPORT_READY = bilingual(
    "ನಿಮ್ಮ ಆರೋಗ್ಯ ಸಾರಾಂಶ (PDF) ಇಲ್ಲಿದೆ. ನಿಮ್ಮ ವೈದ್ಯರು ಏನು ನೋಡಬಹುದು ಎಂದು ಆರಿಸಲು SHARE ಎಂದು ಕಳುಹಿಸಿ.",
    "Here is your health summary (PDF). To choose what your doctor can see, send SHARE.",
)

REPORT_NO_PLAN = bilingual(
    "ನರ್ಸ್ ನಿಮ್ಮ ಡಿಸ್ಚಾರ್ಜ್ ಯೋಜನೆಯನ್ನು ಪರಿಶೀಲಿಸಿದ ನಂತರ ನಿಮ್ಮ ವರದಿ ಸಿದ್ಧವಾಗುತ್ತದೆ.",
    "Your report will be ready after a nurse checks your discharge plan.",
)

REPORT_FAILED = bilingual(
    "ಕ್ಷಮಿಸಿ, ಈಗ ವರದಿ ಮಾಡಲು ಆಗಲಿಲ್ಲ. ಸ್ವಲ್ಪ ಸಮಯದ ನಂತರ ಮತ್ತೆ REPORT ಕಳುಹಿಸಿ.",
    "Sorry, I could not make the report just now. Please send REPORT again in a little while.",
)


SHARE_CHOOSE = bilingual(
    "ನಿಮ್ಮ ವೈದ್ಯರು ಏನು ನೋಡಬಹುದು? ಸಂಖ್ಯೆಗಳನ್ನು ಕಳುಹಿಸಿ, ಉದಾ: 1 2 4\n"
    "1 – ಔಷಧಿಗಳು\n2 – ಲಕ್ಷಣಗಳು\n3 – ಮನಸ್ಥಿತಿ\n4 – ತಪಾಸಣೆಗಳು\n5 – ವೈದ್ಯರಿಗೆ ಪ್ರಶ್ನೆಗಳು\n"
    "ALL – ಎಲ್ಲವೂ\nNO – ಏನನ್ನೂ ಹಂಚಿಕೊಳ್ಳಬೇಡಿ",
    "What can your doctor see? Send the numbers, e.g. 1 2 4\n"
    "1 – Medicines\n2 – Symptoms\n3 – Mood and check-ins\n4 – Check-up visits\n5 – Questions for the doctor\n"
    "ALL – everything\nNO – share nothing",
)


def share_ready(names_kn: list[str], names_en: list[str]) -> str:
    return bilingual(
        f"ನಿಮ್ಮ ವೈದ್ಯರಿಗಾಗಿ ವರದಿ ಇಲ್ಲಿದೆ. ಇದರಲ್ಲಿ ಇವು ಮಾತ್ರ ಇವೆ: {', '.join(names_kn)}.\n"
        "ಈ PDF ಅನ್ನು ನೀವೇ ನಿಮ್ಮ ವೈದ್ಯರಿಗೆ ಕಳುಹಿಸಿ. ನಾವು ಇದನ್ನು ಬೇರೆ ಯಾರಿಗೂ ಕಳುಹಿಸುವುದಿಲ್ಲ.",
        f"Here is a report for your doctor. It has only: {', '.join(names_en)}.\n"
        "Forward this PDF to your doctor yourself. We do not send it to anyone else.",
    )


SHARE_CANCELLED = bilingual("ಸರಿ, ಏನನ್ನೂ ಹಂಚಿಕೊಂಡಿಲ್ಲ.", "OK, nothing was shared.")


# ---------------------------------------------------------------- support when she feels low (app/support/mood.py)

CALL_OFFER = bilingual(
    "ಯಾರ ಜೊತೆಯಾದರೂ ಮಾತನಾಡಬೇಕೆ? 1 ಎಂದು ಕಳುಹಿಸಿ, ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತೆ ನಿಮಗೆ ಕರೆ ಮಾಡುತ್ತಾರೆ.",
    "Would you like to talk to someone? Send 1 and a health worker will call you.",
)

def health_worker_hello(name: str) -> str:
    """The health worker's first message, prefilled on the dashboard (she can edit it).
    Kannada pending review by a fluent reader."""
    return bilingual(
        f"ನಮಸ್ಕಾರ {name}. ನಾನು ನಿಮ್ಮ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತೆ. ನಿಮ್ಮ ಸಂದೇಶ ನೋಡಿದೆ. ನೀವು ಈಗ ಹೇಗಿದ್ದೀರಿ? "
        "ನಾನು ಸ್ವಲ್ಪ ಹೊತ್ತಿನಲ್ಲಿ ನಿಮಗೆ ಕರೆ ಮಾಡುತ್ತೇನೆ.",
        f"Hello {name}. This is your health worker. I saw your message. How are you now? I will call you shortly.",
    )


# Under the agent's reply when she mentions an everyday symptom (monitor level): honest,
# fixed text. It never says anyone was alerted; sending 1 asks for a call (as for low mood).
SYMPTOM_NOTED = bilingual(
    "📝 ಇದನ್ನು ನಿಮ್ಮ ದಾಖಲೆಯಲ್ಲಿ ಬರೆದಿಟ್ಟಿದ್ದೇನೆ. ನಿಮ್ಮ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತೆ ಇದನ್ನು ನೋಡಬಹುದು.",
    "📝 I have noted this in your record, and your health worker can see it.",
)
SYMPTOM_NOTED_CALL = bilingual(
    "📝 ಇದನ್ನು ನಿಮ್ಮ ದಾಖಲೆಯಲ್ಲಿ ಬರೆದಿಟ್ಟಿದ್ದೇನೆ. ನಿಮ್ಮ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತೆ ಇದನ್ನು ನೋಡಬಹುದು. "
    "ಅವರು ನಿಮಗೆ ಕರೆ ಮಾಡಬೇಕೆ? 1 ಎಂದು ಕಳುಹಿಸಿ.",
    "📝 I have noted this in your record, and your health worker can see it. "
    "Would you like them to call you? Send 1.",
)


CALL_REQUESTED = bilingual(
    "ಸರಿ. ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತೆ ಶೀಘ್ರದಲ್ಲೇ ನಿಮಗೆ ಕರೆ ಮಾಡುತ್ತಾರೆ. ಅಲ್ಲಿಯವರೆಗೆ ಮಾತನಾಡಬೇಕು ಅನ್ನಿಸಿದರೆ, "
    "Tele-MANAS 14416 ಗೆ ಉಚಿತವಾಗಿ ಕರೆ ಮಾಡಿ.",
    "OK. A health worker will call you soon. Until then, if you want to talk, call Tele-MANAS 14416 for free.",
)

CALM_VOICE_INTRO = bilingual(
    "🎧 ನಿಮಗಾಗಿ ಒಂದು ಚಿಕ್ಕ ಧ್ವನಿ ಸಂದೇಶ: ಒಂದು ನಿಮಿಷ ನಿಧಾನವಾಗಿ ಉಸಿರಾಡೋಣ.",
    "🎧 A short voice note for you: one minute of slow breathing together.",
)
CALM_VOICE_AGAIN = bilingual(  # the voice note goes out at most once a day; after that, point back to it
    "🎧 ಇಂದು ಕಳುಹಿಸಿದ ಉಸಿರಾಟದ ಧ್ವನಿ ಸಂದೇಶವನ್ನು ಮೇಲೆ ಯಾವಾಗ ಬೇಕಾದರೂ ಮತ್ತೆ ಕೇಳಬಹುದು.",
    "🎧 You can play the breathing voice note from earlier today again, any time (just above).",
)

# What the calm voice note says (app/support/make_voice.py speaks it). [[slnc N]] = N ms of silence.
CALM_VOICE_SCRIPT = (
    "ನಮಸ್ಕಾರ. ಹೆರಿಗೆಯ ನಂತರ ಅನೇಕ ತಾಯಂದಿರಿಗೆ ಹೀಗೆ ಅನ್ನಿಸುತ್ತದೆ. ಇದು ನಿಮ್ಮ ತಪ್ಪಲ್ಲ. ಇದು ಸರಿಹೋಗುತ್ತದೆ. "
    "ನೀವು ಒಬ್ಬರೇ ಇಲ್ಲ. [[slnc 800]] ಈಗ ನನ್ನ ಜೊತೆ ನಿಧಾನವಾಗಿ ಉಸಿರಾಡಿ. [[slnc 600]] "
    "ಮೂಗಿನಿಂದ ಉಸಿರು ಒಳಗೆ ತೆಗೆದುಕೊಳ್ಳಿ. ಒಂದು, ಎರಡು, ಮೂರು, ನಾಲ್ಕು. [[slnc 500]] "
    "ಈಗ ಬಾಯಿಂದ ನಿಧಾನವಾಗಿ ಬಿಡಿ. ಒಂದು, ಎರಡು, ಮೂರು, ನಾಲ್ಕು, ಐದು, ಆರು. [[slnc 1000]] "
    "ಇನ್ನೊಮ್ಮೆ. ಉಸಿರು ಒಳಗೆ. ಒಂದು, ಎರಡು, ಮೂರು, ನಾಲ್ಕು. [[slnc 500]] "
    "ನಿಧಾನವಾಗಿ ಬಿಡಿ. ಒಂದು, ಎರಡು, ಮೂರು, ನಾಲ್ಕು, ಐದು, ಆರು. [[slnc 1000]] "
    "ಚೆನ್ನಾಗಿದೆ. ನೀವು ನಿಮ್ಮ ಮಗುವಿಗಾಗಿ ತುಂಬಾ ಮಾಡುತ್ತಿದ್ದೀರಿ. ನಿಮ್ಮನ್ನೂ ನೋಡಿಕೊಳ್ಳಿ. "
    "ಮಾತನಾಡಬೇಕು ಅನ್ನಿಸಿದರೆ, Tele-MANAS ಒಂದು ನಾಲ್ಕು ನಾಲ್ಕು ಒಂದು ಆರು ಗೆ ಕರೆ ಮಾಡಿ."
)

# One small step a day for a few days after she says she feels low. Simple, free, no reading needed.
SUPPORT_TIPS = [
    ("ಇಂದು ಮಗುವಿನ ಜೊತೆ 10 ನಿಮಿಷ ಬೆಳಗಿನ ಬಿಸಿಲಲ್ಲಿ ಕುಳಿತುಕೊಳ್ಳಿ.",
     "Today, sit in the morning sun with your baby for 10 minutes."),
    ("ಮಗು ಮಲಗಿದಾಗ ನೀವೂ ಸ್ವಲ್ಪ ಮಲಗಿ. ಮನೆಕೆಲಸ ಕಾಯಬಹುದು.",
     "When the baby sleeps, you sleep a little too. Housework can wait."),
    ("ಮನೆಯಲ್ಲಿ ಒಬ್ಬರಿಗೆ ಒಂದು ಕೆಲಸಕ್ಕೆ ಸಹಾಯ ಕೇಳಿ. ಉದಾ: ಮಗುವನ್ನು ಒಂದು ಗಂಟೆ ನೋಡಿಕೊಳ್ಳಲು.",
     "Ask one person at home to help with one thing, like holding the baby for an hour."),
    ("ಇಂದು ಮಗುವಿಗೆ ಒಂದು ಜೋಗುಳ ಹಾಡಿ. ಅದು ನಿಮಗೂ ಮಗುವಿಗೂ ಸಮಾಧಾನ ಕೊಡುತ್ತದೆ.",
     "Sing a lullaby to your baby today. It calms both of you."),
    ("ಬಿಸಿಯಾದ ಊಟ ಮಾಡಿ, ಸಾಕಷ್ಟು ನೀರು ಕುಡಿಯಿರಿ. ನಿಮ್ಮನ್ನು ನೋಡಿಕೊಳ್ಳುವುದೂ ಮಗುವನ್ನು ನೋಡಿಕೊಳ್ಳುವುದೇ.",
     "Eat a warm meal and drink enough water. Caring for yourself is caring for your baby."),
]  # fmt: skip


def support_tip(kn: str, en: str) -> str:
    return bilingual(
        f"🌱 ಇಂದಿನ ಒಂದು ಸಣ್ಣ ಹೆಜ್ಜೆ:\n{kn}\nಹೇಗಿದ್ದೀರಿ ಅಂತ ಯಾವಾಗ ಬೇಕಾದರೂ ಬರೆಯಿರಿ.",
        f"🌱 One small step for today:\n{en}\nWrite to me any time to tell me how you are.",
    )


# ---------------------------------------------------------------- check-up visits (fixed text)

# The evening before a visit, under the "tomorrow" line of her reminder.
VISIT_REPORT_HINT_KN = "📄 ನಾಳೆಯ ತಪಾಸಣೆಗೆ: ನಿಮ್ಮ ಒಂದು ಪುಟದ ಸಾರಾಂಶಕ್ಕಾಗಿ REPORT ಕಳುಹಿಸಿ, ಅಥವಾ ವೈದ್ಯರು ಏನು ನೋಡಬೇಕು ಎಂದು ಆರಿಸಲು SHARE ಕಳುಹಿಸಿ."
VISIT_REPORT_HINT_EN = "📄 For tomorrow's check-up: send REPORT for your one-page summary, or SHARE to choose what your doctor sees."

# The morning after a visit date. {title} and {day} are from her verified plan.
VISIT_ASK = bilingual(
    "ನಮಸ್ಕಾರ {name}. ನೀವು {day_kn} ರಂದು ನಿಮ್ಮ ತಪಾಸಣೆಗೆ ({title}) ಹೋಗಿದ್ದಿರಾ?\n1 – ಹೌದು, ಹೋಗಿದ್ದೆ\n2 – ಇಲ್ಲ, ಹೋಗಲು ಆಗಲಿಲ್ಲ",
    "Hello {name}. Did you go to your check-up ({title}) on {day_en}?\n1 – Yes, I went\n2 – No, I could not go",
)
VISIT_DONE = bilingual(
    "ಧನ್ಯವಾದಗಳು! ನೀವು ತಪಾಸಣೆಗೆ ಹೋಗಿದ್ದನ್ನು ಬರೆದಿಟ್ಟಿದ್ದೇನೆ.",
    "Thank you! I have noted that you went to your check-up.",
)
VISIT_MISSED = bilingual(
    "ತಿಳಿಸಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು. ಹೊಸ ದಿನಾಂಕ ಪಡೆಯಲು ನಿಮ್ಮ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತೆ ನಿಮ್ಮನ್ನು ಸಂಪರ್ಕಿಸುತ್ತಾರೆ. "
    "ಆರೋಗ್ಯ ಸರಿಯಿಲ್ಲ ಅನ್ನಿಸಿದರೆ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
    "Thank you for telling me. Your health worker will contact you to help you get a new date. "
    "If you feel unwell, call 108.",
)
