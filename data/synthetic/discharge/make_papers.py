"""Draw synthetic discharge papers as phone-photo-like JPEGs.

SYNTHETIC DATA ONLY: invented patient, hospital and doctor. Every page carries
a "SYNTHETIC" watermark so it can never pass for a real record.

    python -m data.synthetic.discharge.make_papers

Writes, next to this file:
    shwetha_summary.jpg       printed discharge summary
    shwetha_prescription.jpg  handwritten-style prescription
    shwetha_expected.json     the plan a careful nurse would approve (for tests / Phase 8 eval)

The page renderers are reused by `cases.py`, which draws the 19 other eval cases.
"""

import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
FONTS = Path("/System/Library/Fonts/Supplemental")
W, H = 1240, 1754  # A4 at 150 dpi

PRINT = FONTS / "Arial.ttf"
PRINT_BOLD = FONTS / "Arial Bold.ttf"
HAND = FONTS / "Bradley Hand Bold.ttf"

SUMMARY = [
    ("h1", "SYNTHETIC DISTRICT HOSPITAL, TUMAKURU"),
    ("h2", "Department of Obstetrics & Gynaecology"),
    ("h2", "DISCHARGE SUMMARY"),
    ("rule", ""),
    ("kv", "Name: Shwetha (synthetic)          Age: 27 yrs          IP No: SYN-2026-0417"),
    ("kv", "Date of admission: 08/12/2026     Date of delivery: 09/12/2026"),
    ("kv", "Date of discharge: 11/12/2026"),
    ("gap", ""),
    ("b", "Diagnosis:"),
    ("p", "G2P2L2, term pregnancy. Normal vaginal delivery with right mediolateral"),
    ("p", "episiotomy on 09/12/2026 at 06:40 AM."),
    ("b", "Course / risk factors:"),
    ("p", "Gestational hypertension (BP 146/94 at admission), started on Tab. Labetalol."),
    ("p", "Moderate anaemia, Hb 9.8 g/dL."),
    ("b", "Baby:"),
    ("p", "Live male baby, 3.1 kg, cried at birth, APGAR 8/9. Mother and baby stable."),
    ("gap", ""),
    ("b", "Advice on discharge:"),
    ("p", "1. Sitz bath twice daily. Keep the episiotomy wound clean and dry."),
    ("p", "2. Check BP at the nearest PHC every 3 days."),
    ("p", "3. Exclusive breastfeeding, on demand."),
    ("p", "4. High-protein, iron-rich diet. Drink plenty of fluids."),
    ("p", "5. Medicines as per prescription attached."),
    ("b", "Return to hospital IMMEDIATELY if:"),
    ("p", "Heavy bleeding or clots, fever, severe headache or blurred vision, fits,"),
    ("p", "breathlessness, foul-smelling discharge, pain or swelling at the stitch site,"),
    ("p", "swelling of face or hands."),
    ("gap", ""),
    ("b", "Follow-up:"),
    ("p", "1. Episiotomy wound check after 1 week, OPD 2."),
    ("p", "2. Postnatal check-up at 6 weeks on 20/01/2027 at 10:00 AM, OPD 2."),
    ("gap", ""),
    ("gap", ""),
    ("kv", "Dr. A. Rao (synthetic), MS (OBG)                    Signature: ______________"),
]

PRESCRIPTION = [
    "Rx                                   11/12/26",
    "Shwetha (synthetic), 27 F",
    "",
    "1) Tab. Labetalol 100 mg      1-0-1   x 14 days",
    "2) Tab. Ferrous sulphate + Folic acid",
    "                              0-0-1   x 3 months   after food",
    "3) Tab. Calcium 500 mg        1-1-0   x 3 months",
    "4) Tab. Paracetamol 500 mg    SOS for pain (max 3/day)",
    "5) Cap. Cefalexin 500 mg      1-1-1   x 5 days",
    "",
    "   Iron & calcium - not together.",
    "",
    "                                   Dr. A. Rao (synthetic)",
]

# What a careful nurse would approve. Times map 1-0-1 style patterns to the
# default slots (morning 08:00, afternoon 14:00, night 20:00); courses start on
# the discharge date; "after 1 week" counts from discharge.
EXPECTED = {
    "mother": {"name": "Shwetha (synthetic)"},
    "delivery": {
        "date": "2026-12-09",
        "type": "vaginal",
        "discharge_date": "2026-12-11",
        "hospital": "Synthetic District Hospital, Tumakuru",
        "baby_birth_weight_g": 3100,
    },
    "risk_factors": ["Gestational hypertension", "Moderate anaemia (Hb 9.8 g/dL)"],
    "medications": [
        {"name": "Labetalol 100 mg", "times": ["08:00", "20:00"], "end_date": "2026-12-24"},
        {"name": "Ferrous sulphate + Folic acid", "times": ["20:00"], "end_date": "2027-03-10"},
        {"name": "Calcium 500 mg", "times": ["08:00", "14:00"], "end_date": "2027-03-10"},
        {"name": "Paracetamol 500 mg", "times": [], "end_date": None},
        {"name": "Cefalexin 500 mg", "times": ["08:00", "14:00", "20:00"], "end_date": "2026-12-15"},
    ],
    "appointments": [
        {"title": "Episiotomy wound check", "date": "2026-12-18", "time": None},
        {"title": "6-week postnatal check-up", "date": "2027-01-20", "time": "10:00"},
    ],
}


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


def _watermark(page: Image.Image) -> Image.Image:
    layer = Image.new("RGBA", page.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    font = _font(PRINT_BOLD, 110)
    draw.multiline_text((W // 2, H // 2), "SYNTHETIC\nNOT A REAL PATIENT", font=font,
                        fill=(200, 30, 30, 45), anchor="mm", align="center", spacing=30)  # fmt: skip
    layer = layer.rotate(35, resample=Image.Resampling.BICUBIC, center=(W // 2, H // 2))
    small = _font(PRINT_BOLD, 26)
    ImageDraw.Draw(layer).text((40, H - 50), "SYNTHETIC DEMO DOCUMENT - Aaroh hackathon",
                               font=small, fill=(200, 30, 30, 160))  # fmt: skip
    return Image.alpha_composite(page.convert("RGBA"), layer).convert("RGB")


def _photo(page: Image.Image, seed: int) -> Image.Image:
    """Make a flat page look like a phone photo: table behind, slight tilt, soft focus, grain."""
    rng = random.Random(seed)
    page = _watermark(page)
    canvas = Image.new("RGB", (W + 160, H + 160), (92, 74, 60))  # wooden table
    tilted = page.rotate(rng.uniform(-2.0, 2.0), expand=True, fillcolor=(92, 74, 60),
                         resample=Image.Resampling.BICUBIC)  # fmt: skip
    canvas.paste(tilted, ((canvas.width - tilted.width) // 2, (canvas.height - tilted.height) // 2))
    canvas = canvas.filter(ImageFilter.GaussianBlur(0.8))
    noise = Image.effect_noise(canvas.size, 18).convert("RGB")
    canvas = Image.blend(canvas, noise, 0.06)
    # Uneven light: a little darker towards the bottom, as under a phone held at an angle.
    shade = Image.linear_gradient("L").resize(canvas.size)
    canvas = Image.composite(canvas, Image.new("RGB", canvas.size, (40, 32, 26)),
                             shade.point(lambda v: 255 - v // 6))  # fmt: skip
    return canvas


def summary_page(lines: list[tuple[str, str]] = SUMMARY) -> Image.Image:
    page = Image.new("RGB", (W, H), (250, 248, 242))
    draw = ImageDraw.Draw(page)
    fonts = {"h1": _font(PRINT_BOLD, 44), "h2": _font(PRINT_BOLD, 32),
             "b": _font(PRINT_BOLD, 28), "p": _font(PRINT, 28), "kv": _font(PRINT, 28)}  # fmt: skip
    y = 90
    for kind, text in lines:
        if kind == "rule":
            draw.line((80, y, W - 80, y), fill=(40, 40, 40), width=3)
            y += 24
        elif kind == "gap":
            y += 22
        elif kind in ("h1", "h2"):
            draw.text((W // 2, y), text, font=fonts[kind], fill=(20, 20, 60), anchor="mt")
            y += 62 if kind == "h1" else 48
        else:
            x = 80 if kind != "p" else 110
            draw.text((x, y), text, font=fonts[kind], fill=(25, 25, 25))
            y += 44
    return page


def prescription_page(lines: list[str] = PRESCRIPTION, hospital: str = "SYNTHETIC DISTRICT HOSPITAL, TUMAKURU",
                      handwritten: bool = True, seed: int = 7) -> Image.Image:  # fmt: skip
    page = Image.new("RGB", (W, H), (252, 252, 247))
    draw = ImageDraw.Draw(page)
    draw.rectangle((0, 0, W, 170), fill=(225, 236, 245))
    draw.text((W // 2, 50), hospital, font=_font(PRINT_BOLD, 40), fill=(20, 40, 90), anchor="mt")
    draw.text((W // 2, 110), "OBG Department  |  Prescription", font=_font(PRINT, 28),
              fill=(20, 40, 90), anchor="mt")  # fmt: skip
    for i in range(14):  # ruled lines
        draw.line((60, 300 + i * 82, W - 60, 300 + i * 82), fill=(205, 215, 230), width=2)
    font = _font(HAND, 40) if handwritten else _font(PRINT, 30)
    rng = random.Random(seed)
    y = 240
    for line in lines:
        if line:
            dx, dy = (rng.randint(-6, 6), rng.randint(-4, 4)) if handwritten else (0, 0)
            draw.text((80 + dx, y + dy), line, font=font, fill=(20, 30, 110) if handwritten else (25, 25, 25))
        y += 82
    return page


def main() -> None:
    _photo(summary_page(), seed=1).save(HERE / "shwetha_summary.jpg", quality=82)
    _photo(prescription_page(), seed=2).save(HERE / "shwetha_prescription.jpg", quality=82)
    (HERE / "shwetha_expected.json").write_text(json.dumps(EXPECTED, indent=2) + "\n")
    print("Wrote", ", ".join(p.name for p in sorted(HERE.glob("shwetha_*"))))


if __name__ == "__main__":
    main()
