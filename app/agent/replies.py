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

NOT_AVAILABLE_YET = bilingual(
    "ಈ ಸೌಲಭ್ಯ ಇನ್ನೂ ಲಭ್ಯವಿಲ್ಲ. ಶೀಘ್ರದಲ್ಲೇ ಬರಲಿದೆ.",
    "This is not available yet. It is coming soon.",
)

VOICE_NOT_YET = bilingual(
    "ನಿಮ್ಮ ಧ್ವನಿ ಸಂದೇಶ ತಲುಪಿದೆ. ಧ್ವನಿ ಸಂದೇಶಗಳನ್ನು ಅರ್ಥಮಾಡಿಕೊಳ್ಳುವ ಸೌಲಭ್ಯ ಶೀಘ್ರದಲ್ಲೇ ಬರಲಿದೆ. "
    "ದಯವಿಟ್ಟು ಈಗ ಟೈಪ್ ಮಾಡಿ. ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ.",
    "Got your voice note. Voice notes come in Phase 3, so please type for now. "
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
