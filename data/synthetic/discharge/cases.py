"""19 more synthetic discharge cases for the Phase 8 eval (Shwetha is case 01).

SYNTHETIC DATA ONLY: invented mothers, hospitals and doctors; every page carries a
"SYNTHETIC" watermark (see make_papers.py).

    python -m data.synthetic.discharge.cases

Writes cases/NN_name/{summary.jpg, prescription.jpg, expected.json}. The cases are
built from a fixed seed, so the same command always draws the same papers. They vary
what makes reading hard: delivery type, dosing styles (1-0-1, BD, OD, TDS, HS, SOS),
durations in days, weeks or months, medicines with no end date, follow-ups as dates
or as "after 1 week", and handwritten or printed prescriptions.

expected.json uses the same rules as shwetha_expected.json: times map to the default
slots (morning 08:00, afternoon 14:00, night 20:00); courses start on the discharge
date and include it; "after N days/weeks" counts from discharge; a month is 30 days.
"""

import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from data.synthetic.discharge.make_papers import _photo, prescription_page, summary_page

HERE = Path(__file__).resolve().parent
OUT = HERE / "cases"
SHWETHA = ("01_shwetha", [HERE / "shwetha_summary.jpg", HERE / "shwetha_prescription.jpg"], HERE / "shwetha_expected.json")

SLOTS = {"1-0-1": ["08:00", "20:00"], "1-1-1": ["08:00", "14:00", "20:00"], "0-0-1": ["20:00"],
         "1-0-0": ["08:00"], "1-1-0": ["08:00", "14:00"], "0-1-0": ["14:00"], "BD": ["08:00", "20:00"],
         "OD": ["08:00"], "TDS": ["08:00", "14:00", "20:00"], "HS": ["20:00"], "SOS": []}  # fmt: skip
UNIT_DAYS = {"days": 1, "weeks": 7, "months": 30}

NAMES = ["Kavya", "Divya", "Pooja", "Ramya", "Anitha", "Bhavya", "Sahana", "Rekha", "Meghana", "Nandini",
         "Pavithra", "Asha", "Shruthi", "Deepa", "Yashoda", "Manjula", "Sowmya", "Chaitra", "Geetha"]  # fmt: skip
HOSPITALS = ["District Hospital, Mandya", "Taluk Hospital, Kunigal", "MCH Hospital, Mysuru",
             "General Hospital, Hassan", "Community Health Centre, Maddur", "District Hospital, Chitradurga"]  # fmt: skip
DELIVERIES = ["vaginal", "c_section", "vaginal", "c_section", "assisted", "vaginal", "c_section", "vaginal",
              "c_section", "assisted", "vaginal", "c_section", "vaginal", "c_section", "vaginal", "assisted",
              "c_section", "vaginal", "c_section"]  # fmt: skip


@dataclass
class Med:
    form: str  # Tab. / Cap. / Syp.
    name: str  # as a nurse would enter it
    freq: str  # as written: "1-0-1", "BD", "SOS"
    duration: tuple[int, str] | None  # (3, "months"); None = no end written
    note: str | None = None

    @property
    def written(self) -> tuple[str, str]:
        """(medicine, how to take it) as written on the prescription."""
        how = "SOS for pain (max 3/day)" if self.freq == "SOS" else self.freq
        if self.duration:
            value, unit = self.duration
            how += f"   x {value} {unit if value != 1 else unit.removesuffix('s')}"
        elif self.freq != "SOS":
            how += "   continue"
        return f"{self.form} {self.name}", how


@dataclass
class Appt:
    title: str
    when: date
    after_days: int | None = None  # written as "after N days/1 week" instead of a date
    time: str | None = None  # "10:00"


@dataclass
class Case:
    number: int
    name: str
    age: int
    delivery_type: str
    delivery_text: str
    delivered: date
    discharged: date
    hospital: str
    baby_g: int
    baby_sex: str
    risks: list[str]
    meds: list[Med]
    appts: list[Appt]
    handwritten: bool
    episiotomy: bool = False
    extra_advice: list[str] = field(default_factory=list)

    @property
    def slug(self) -> str:
        return f"{self.number:02d}_{self.name.lower()}"


# ---------------------------------------------------------------- building cases


def _antibiotic(rng: random.Random) -> Med:
    return rng.choice([
        Med("Cap.", "Cefalexin 500 mg", "1-1-1", (5, "days")),
        Med("Tab.", "Amoxicillin + Clavulanic acid 625 mg", rng.choice(["1-0-1", "BD"]), (5, "days"), "after food"),
        Med("Tab.", "Cefixime 200 mg", "BD", (5, "days")),
        Med("Tab.", "Metronidazole 400 mg", "TDS", (5, "days"), "after food"),
    ])  # fmt: skip


def build_case(number: int, rng: random.Random) -> Case:
    kind = DELIVERIES[number - 2]
    discharged = date(2026, 11, 20) + timedelta(days=rng.randint(0, 21))
    stay = {"vaginal": 2, "assisted": 3, "c_section": 4}[kind]
    delivered = discharged - timedelta(days=stay)
    episiotomy = kind == "assisted" or (kind == "vaginal" and rng.random() < 0.6)
    if kind == "vaginal":
        text = "Normal vaginal delivery" + (" with episiotomy" if episiotomy else "")
    elif kind == "assisted":
        text = rng.choice(["Vacuum-assisted vaginal delivery", "Outlet forceps delivery"]) + " with episiotomy"
    else:
        text = rng.choice(["Emergency LSCS for fetal distress", "Emergency LSCS for non-progress of labour",
                           "Elective LSCS (previous LSCS)", "Elective LSCS for breech presentation"])  # fmt: skip

    risks: list[str] = []
    meds: list[Med] = []
    conditions = rng.sample(["hypertension", "anaemia", "thyroid", "diabetes", "none", "none"], k=2)
    if "hypertension" in conditions:
        bp = f"{rng.randint(142, 156)}/{rng.randint(92, 100)}"
        risks.append(f"Gestational hypertension (BP {bp}).")
        meds.append(rng.choice([Med("Tab.", "Labetalol 100 mg", "1-0-1", (14, "days")),
                                Med("Tab.", "Nifedipine 10 mg", "1-0-1", (7, "days"))]))  # fmt: skip
    if "anaemia" in conditions:
        risks.append(f"Moderate anaemia, Hb {rng.choice(['8.9', '9.2', '9.6', '10.1'])} g/dL.")
    if "thyroid" in conditions:
        risks.append("Hypothyroidism, on treatment.")
        meds.append(Med("Tab.", "Levothyroxine 50 mcg", "1-0-0", None, "empty stomach"))
    if "diabetes" in conditions:
        risks.append("Type 2 diabetes mellitus.")
        meds.append(Med("Tab.", "Metformin 500 mg", "1-0-1", (6, "weeks"), "after food"))
    if kind == "c_section" or (episiotomy and rng.random() < 0.6):
        meds.append(_antibiotic(rng))
    if kind == "c_section" and rng.random() < 0.6:
        meds.append(Med("Tab.", "Pantoprazole 40 mg", "OD", (7, "days"), "before breakfast"))
    if kind == "c_section" and rng.random() < 0.4:
        meds.append(Med("Tab.", "Diclofenac 50 mg", "1-0-1", (3, "days"), "after food"))
    meds.append(Med("Tab.", "Ferrous sulphate + Folic acid", rng.choice(["0-0-1", "1-0-0", "OD"]),
                    rng.choice([(3, "months"), (100, "days")]), "after food"))  # fmt: skip
    meds.append(Med("Tab.", "Calcium 500 mg + Vitamin D3", rng.choice(["1-0-1", "1-1-0", "BD"]),
                    rng.choice([(3, "months"), (6, "weeks")])))  # fmt: skip
    if rng.random() < 0.8:
        meds.append(Med("Tab.", rng.choice(["Paracetamol 500 mg", "Paracetamol 650 mg"]), "SOS", None))
    if rng.random() < 0.25:
        meds.append(Med("Syp.", "Lactulose 15 ml", "HS", (7, "days")))
    if rng.random() < 0.2:
        meds.append(Med("Cap.", "Vitamin B-complex", "0-1-0", (1, "months")))

    appts: list[Appt] = []
    if kind == "c_section" or episiotomy:
        title = "Suture removal" if kind == "c_section" else "Episiotomy wound check"
        if rng.random() < 0.5:
            appts.append(Appt(title, discharged + timedelta(days=7), after_days=7))
        else:
            appts.append(Appt(title, discharged + timedelta(days=rng.randint(4, 8)),
                              time=rng.choice([None, "10:00", "11:30"])))  # fmt: skip
    if "hypertension" in conditions:
        appts.append(Appt("BP review", discharged + timedelta(days=rng.choice([3, 4, 5])), time="09:00"))
    appts.append(Appt("6-week postnatal check-up", delivered + timedelta(days=42),
                      time=rng.choice([None, "10:00", "09:30"])))  # fmt: skip

    return Case(
        number=number, name=NAMES[number - 2], age=rng.randint(19, 34), delivery_type=kind,
        delivery_text=text, delivered=delivered, discharged=discharged, hospital=rng.choice(HOSPITALS),
        baby_g=rng.randrange(2450, 3650, 50), baby_sex=rng.choice(["male", "female"]), risks=risks,
        meds=meds, appts=appts, handwritten=rng.random() < 0.65, episiotomy=episiotomy,
    )  # fmt: skip


def build_cases() -> list[Case]:
    rng = random.Random(2026)
    return [build_case(n, rng) for n in range(2, 21)]


# ---------------------------------------------------------------- the papers


def _d(day: date) -> str:
    return day.strftime("%d/%m/%Y")


def _t(hhmm: str) -> str:
    h, m = map(int, hhmm.split(":"))
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def _kg(grams: int) -> str:
    return f"{grams / 1000:.2f}".rstrip("0").rstrip(".")


def summary_lines(case: Case) -> list[tuple[str, str]]:
    admitted = case.delivered - timedelta(days=1)
    lines: list[tuple[str, str]] = [
        ("h1", f"SYNTHETIC {case.hospital.upper()}"),
        ("h2", "Department of Obstetrics & Gynaecology"),
        ("h2", "DISCHARGE SUMMARY"),
        ("rule", ""),
        ("kv", f"Name: {case.name} (synthetic)          Age: {case.age} yrs          IP No: SYN-2026-{case.number:04d}"),
        ("kv", f"Date of admission: {_d(admitted)}     Date of delivery: {_d(case.delivered)}"),
        ("kv", f"Date of discharge: {_d(case.discharged)}"),
        ("gap", ""),
        ("b", "Diagnosis:"),
        ("p", f"Term pregnancy. {case.delivery_text} on {_d(case.delivered)}."),
        ("b", "Course / risk factors:"),
        *[("p", r) for r in (case.risks or ["Uneventful."])],
        ("b", "Baby:"),
        ("p", f"Live {case.baby_sex} baby, {_kg(case.baby_g)} kg, cried at birth. Mother and baby stable."),
        ("gap", ""),
        ("b", "Advice on discharge:"),
    ]  # fmt: skip
    advice = ["Keep the wound clean and dry." if case.delivery_type == "c_section"
              else "Sitz bath twice daily. Keep the stitches clean and dry." if case.episiotomy
              else "Perineal hygiene, change pads often.",
              "Exclusive breastfeeding, on demand.", "Iron-rich diet. Drink plenty of fluids.",
              "Medicines as per prescription attached."]  # fmt: skip
    lines += [("p", f"{i}. {a}") for i, a in enumerate(advice, 1)]
    lines += [
        ("b", "Return to hospital IMMEDIATELY if:"),
        ("p", "Heavy bleeding or clots, fever, severe headache or blurred vision, fits,"),
        ("p", "breathlessness, foul-smelling discharge, wound pain or swelling."),
        ("gap", ""),
        ("b", "Follow-up:"),
    ]
    for i, appt in enumerate(case.appts, 1):
        if appt.after_days:
            when = "after 1 week" if appt.after_days == 7 else f"after {appt.after_days} days"
        else:
            when = f"on {_d(appt.when)}" + (f" at {_t(appt.time)}" if appt.time else "")
        lines.append(("p", f"{i}. {appt.title} {when}, OPD {case.number % 4 + 1}."))
    lines += [("gap", ""), ("kv", "Dr. S. Murthy (synthetic), MS (OBG)              Signature: ______________")]
    return lines


def prescription_lines(case: Case) -> list[str]:
    lines = [f"Rx                                   {case.discharged.strftime('%d/%m/%y')}",
             f"{case.name} (synthetic), {case.age} F", ""]  # fmt: skip
    for i, med in enumerate(case.meds, 1):
        drug, how = med.written
        first = f"{i}) {drug}"
        if len(first) + len(how) > 44:  # too long for one handwritten line
            lines += [first, f"      {how}" + (f"   {med.note}" if med.note else "")]
        else:
            lines.append(f"{first:<30}{how}")
            if med.note:
                lines.append(f"      {med.note}")
    lines += ["", "                         Dr. S. Murthy (synthetic)"]
    return lines


def expected(case: Case) -> dict[str, Any]:
    """The plan a careful nurse would approve (same shape as shwetha_expected.json)."""
    meds = []
    for med in case.meds:
        end = None
        if med.duration:
            value, unit = med.duration
            end = (case.discharged + timedelta(days=value * UNIT_DAYS[unit] - 1)).isoformat()
        meds.append({"name": med.name, "times": SLOTS[med.freq], "end_date": end})
    return {
        "mother": {"name": f"{case.name} (synthetic)"},
        "delivery": {
            "date": case.delivered.isoformat(),
            "type": case.delivery_type,
            "discharge_date": case.discharged.isoformat(),
            "hospital": f"Synthetic {case.hospital}",
            "baby_birth_weight_g": case.baby_g,
        },
        "risk_factors": [r.rstrip(".") for r in case.risks],
        "medications": meds,
        "appointments": [{"title": a.title, "date": a.when.isoformat(), "time": a.time} for a in case.appts],
    }


def all_cases() -> list[tuple[str, list[Path], Path]]:
    """(case id, photos, expected.json) for all 20 eval cases, Shwetha first."""
    rest = [(c.slug, [OUT / c.slug / "summary.jpg", OUT / c.slug / "prescription.jpg"], OUT / c.slug / "expected.json")
            for c in build_cases()]  # fmt: skip
    return [SHWETHA, *rest]


def main() -> None:
    for case in build_cases():
        folder = OUT / case.slug
        folder.mkdir(parents=True, exist_ok=True)
        _photo(summary_page(summary_lines(case)), seed=case.number * 10 + 1).save(folder / "summary.jpg", quality=82)
        page = prescription_page(prescription_lines(case), hospital=f"SYNTHETIC {case.hospital.upper()}",
                                 handwritten=case.handwritten, seed=case.number)  # fmt: skip
        _photo(page, seed=case.number * 10 + 2).save(folder / "prescription.jpg", quality=82)
        (folder / "expected.json").write_text(json.dumps(expected(case), indent=2) + "\n")
    print(f"Wrote {len(build_cases())} cases in {OUT}")


if __name__ == "__main__":
    main()
