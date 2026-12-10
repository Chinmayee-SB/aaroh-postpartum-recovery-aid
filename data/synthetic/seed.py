"""Seed one synthetic mother, Lakshmi, with a verified care plan.

SYNTHETIC DATA ONLY: no real patient, phone number or hospital record.

    python -m data.synthetic.seed          # add Lakshmi if missing
    python -m data.synthetic.seed --reset  # wipe the app DB and re-seed

The app also calls `seed_demo` on startup when Lakshmi is missing.
"""

import argparse
from datetime import date, time

from sqlmodel import Session, SQLModel, select

from app.db import get_engine, init_db
from app.models import (
    Appointment,
    CarePlan,
    Consent,
    DeliveryType,
    Medication,
    Mother,
    MotherStatus,
    PlanStatus,
    utcnow,
)

LAKSHMI_PHONE = "+910000000001"  # deliberately not a real Indian mobile number

DELIVERY_DATE = date(2026, 12, 8)
DISCHARGE_DATE = date(2026, 12, 10)
SHORT_COURSE_END = date(2026, 12, 14)  # 5-day antibiotic / painkiller course
LONG_COURSE_END = date(2027, 6, 8)  # IFA and calcium for 180 days after delivery


def seed_demo(session: Session) -> Mother:
    """Create Lakshmi and her verified plan. Idempotent: returns her if she exists."""
    existing = session.exec(select(Mother).where(Mother.phone == LAKSHMI_PHONE)).first()
    if existing:
        return existing

    mother = Mother(
        phone=LAKSHMI_PHONE,
        name="Lakshmi",
        language="kn",
        age=24,
        district="Tumakuru",
        delivery_date=DELIVERY_DATE,
        delivery_type=DeliveryType.c_section,
        delivery_hospital="Synthetic District Hospital, Tumakuru",
        baby_birth_weight_g=2900,
        status=MotherStatus.active,
        morning_reminder_time=time(8, 0),
        evening_reminder_time=time(20, 0),
        checkin_enabled=True,
        checkin_time=time(18, 0),
        checkin_every_days=1,
    )
    session.add(mother)
    session.flush()  # assigns mother.id
    assert mother.id is not None

    session.add(
        Consent(
            mother_id=mother.id,
            share_with_doctor=True,
            shared_categories=["medications", "symptoms", "appointments", "questions"],
            emergency_contacts=[
                {"name": "Ravi (synthetic)", "phone": "+910000000002", "relation": "husband"},
            ],
        )
    )

    plan = CarePlan(
        mother_id=mother.id,
        status=PlanStatus.verified,
        delivery={
            "date": DELIVERY_DATE.isoformat(),
            "type": "Lower segment C-section (LSCS)",
            "indication": "Prolonged labour",
            "discharge_date": DISCHARGE_DATE.isoformat(),
            "baby": "Live female baby, 2.9 kg, healthy",
            "hospital": "Synthetic District Hospital, Tumakuru",
        },
        risk_factors=["Mild anaemia (Hb 10.2 g/dL)"],
        instructions=[
            "Keep the stitches clean and dry; do not apply anything on the wound.",
            "Do not lift heavy objects for 6 weeks.",
            "Breastfeed the baby on demand, at least 8 times a day.",
            "Eat iron-rich food and drink plenty of water.",
            "Take iron tablets at night and calcium during the day, not together.",
        ],
        warning_signs=[
            "Heavy bleeding (soaking a pad in less than an hour) or large clots",
            "Fever or chills",
            "Severe headache, blurred vision or fits",
            "Difficulty breathing or chest pain",
            "Severe pain in the abdomen",
            "Foul-smelling vaginal discharge",
            "Stitches red, swollen, oozing pus or opening",
            "Pain, redness or swelling in one leg",
            "Feeling very sad or hopeless, or thoughts of harming yourself or the baby",
        ],
        verified_by="S. Kavya, staff nurse (synthetic)",
        verified_at=utcnow(),
    )
    session.add(plan)
    session.flush()

    meds = [
        Medication(
            name="Iron and folic acid (IFA)",
            dose="1 tablet",
            purpose="iron / anaemia",
            times=["20:00"],
            instructions="after dinner; not with calcium or tea",
            start_date=DISCHARGE_DATE,
            end_date=LONG_COURSE_END,
        ),
        Medication(
            name="Calcium 500 mg + Vitamin D3",
            dose="1 tablet",
            purpose="calcium",
            times=["09:00", "14:00"],
            instructions="after breakfast and after lunch",
            start_date=DISCHARGE_DATE,
            end_date=LONG_COURSE_END,
        ),
        Medication(
            name="Paracetamol 650 mg",
            dose="1 tablet",
            purpose="pain relief",
            times=["08:00", "14:00", "20:00"],
            instructions="after food",
            start_date=DISCHARGE_DATE,
            end_date=SHORT_COURSE_END,
        ),
        Medication(
            name="Amoxicillin + Clavulanic acid 625 mg",
            dose="1 tablet",
            purpose="antibiotic",
            times=["08:00", "20:00"],
            instructions="after food; finish the full course",
            start_date=DISCHARGE_DATE,
            end_date=SHORT_COURSE_END,
        ),
    ]
    for med in meds:
        med.mother_id = mother.id
        med.care_plan_id = plan.id
        session.add(med)

    session.add_all(
        [
            Appointment(
                mother_id=mother.id,
                care_plan_id=plan.id,
                title="Stitch check (day 7)",
                kind="stitch_check",
                scheduled_date=date(2026, 12, 15),
                scheduled_time=time(10, 0),
                location="Synthetic District Hospital, OPD 3",
            ),
            Appointment(
                mother_id=mother.id,
                care_plan_id=plan.id,
                title="6-week postnatal check-up",
                kind="postnatal_6_week",
                scheduled_date=date(2027, 1, 19),
                scheduled_time=time(10, 0),
                location="Synthetic District Hospital, OPD 3",
            ),
        ]
    )

    session.commit()
    session.refresh(mother)
    return mother


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reset", action="store_true", help="drop all app tables first")
    args = parser.parse_args()

    if args.reset:
        import app.models  # noqa: F401

        SQLModel.metadata.drop_all(get_engine())
    init_db()
    with Session(get_engine()) as session:
        mother = seed_demo(session)
        print(f"Seeded {mother.name} ({mother.phone}), status={mother.status.value}")


if __name__ == "__main__":
    main()
