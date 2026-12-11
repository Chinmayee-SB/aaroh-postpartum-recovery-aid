import pytest

from app.agent.policy import check_reply


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("This is nothing to worry about.", "dismissive"),
        ("Don't worry, it's normal after a C-section.", "dismissive"),
        ("ಚಿಂತಿಸಬೇಡಿ", "dismissive"),
        ("You can stop the antibiotic tablets now.", "dose_change"),
        ("Take an extra tablet if the pain is bad.", "dose_change"),
        ("Double the dose of paracetamol.", "dose_change"),
        ("This sounds like an infection.", "diagnosis"),
        ("You probably have anaemia.", "diagnosis"),
    ],
)
def test_blocked(text: str, rule: str) -> None:
    assert rule in check_reply(text)


@pytest.mark.parametrize(
    "text",
    [
        "At 8 PM take Iron and folic acid (IFA), Paracetamol 650 mg and Amoxicillin + Clavulanic acid 625 mg.",
        "Your stitch check is on 15 December at 10 AM.",
        "I have noted this for your doctor. Please contact your doctor or ASHA worker, and call 108 in an emergency.",
        "I'm sorry your stitches hurt. I have added it to your timeline.",
    ],
)
def test_allowed(text: str) -> None:
    assert check_reply(text) == []
