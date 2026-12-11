"""Discharge papers -> verified plan. Gemini is faked; everything else is real
(LangGraph interrupt/resume, SQLite, routes, photo files)."""

import json
from datetime import date, time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.agent import replies
from app.agent.discharge_graph import decide, get_discharge_graph, waiting_for_review
from app.agent.memory import get_checkpointer
from app.agent.tools import verified_plan_json
from app.models import (
    Appointment,
    AuditLog,
    CarePlan,
    DeliveryType,
    Direction,
    Medication,
    Message,
    MessageKind,
    Mother,
    MotherStatus,
    PlanStatus,
)
from app.pipelines.discharge import (
    PapersReading,
    PlanDraft,
    ReadAppointment,
    ReadDelivery,
    ReadMedication,
    build_draft,
)
from app.web.dashboard import SAMPLE_DIR, SAMPLE_MOTHER, form_to_draft, normalise_phone
from tests.conftest import FakeChatModel

TODAY = date(2026, 12, 11)
EXPECTED = json.loads((SAMPLE_DIR / "shwetha_expected.json").read_text())


def med(name: str, frequency: str, *, pattern: str | None = None, value: int | None = None,
        unit: str | None = None, as_needed: bool = False, confidence: float = 0.95,
        instructions: str | None = None) -> ReadMedication:  # fmt: skip
    return ReadMedication(name=name, dose="1 tablet", pattern=pattern, frequency_text=frequency,
                          as_needed=as_needed, duration_value=value, duration_unit=unit,  # type: ignore[arg-type]
                          instructions=instructions, confidence=confidence)  # fmt: skip


def shwetha_reading(**overrides: Any) -> PapersReading:
    """What a good reading of the synthetic sample papers looks like."""
    data: dict[str, Any] = dict(
        patient_name="Shwetha (synthetic)",
        patient_age=27,
        delivery=ReadDelivery(date="2026-12-09", type="vaginal", type_text="Normal vaginal delivery with episiotomy",
                              admission_date="2026-12-08", discharge_date="2026-12-11",
                              hospital="Synthetic District Hospital, Tumakuru",
                              baby="Live male baby, 3.1 kg", baby_birth_weight_g=3100),  # fmt: skip
        risk_factors=["Gestational hypertension", "Moderate anaemia (Hb 9.8 g/dL)"],
        instructions=["Sitz bath twice daily", "Check BP at the PHC every 3 days"],
        warning_signs=["Heavy bleeding or clots", "Fever", "Severe headache or blurred vision"],
        medications=[
            med("Labetalol 100 mg", "1-0-1", pattern="1-0-1", value=14, unit="days"),
            med("Ferrous sulphate + Folic acid", "0-0-1", pattern="0-0-1", value=3, unit="months",
                instructions="after food"),
            med("Calcium 500 mg", "1-1-0", pattern="1-1-0", value=3, unit="months"),
            med("Paracetamol 500 mg", "SOS for pain (max 3/day)", as_needed=True),
            med("Cefalexin 500 mg", "1-1-1", pattern="1-1-1", value=5, unit="days"),
        ],
        appointments=[
            ReadAppointment(title="Episiotomy wound check", kind="stitch_check", after_value=1,
                            after_unit="weeks", location="OPD 2", confidence=0.9),
            ReadAppointment(title="6-week postnatal check-up", kind="postnatal_6_week", date="2027-01-20",
                            time="10:00", location="OPD 2", confidence=0.95),
        ],
    )  # fmt: skip
    data.update(overrides)
    return PapersReading(**data)


# ---------------------------------------------------------------- reading -> draft (plain code)


def test_draft_matches_the_expected_plan() -> None:
    draft, uncertain = build_draft(shwetha_reading(), registered_name="Shwetha (synthetic)", today=TODAY)
    final = PlanDraft.model_validate(draft)

    assert final.delivery.date.isoformat() == EXPECTED["delivery"]["date"]
    assert final.delivery.type == EXPECTED["delivery"]["type"]
    for got, want in zip(final.medications, EXPECTED["medications"], strict=True):
        assert got.name == want["name"]
        assert got.times == want["times"]
        assert (got.end_date.isoformat() if got.end_date else None) == want["end_date"]
        assert got.start_date == date(2026, 12, 11)  # courses start on discharge
    for got, want in zip(final.appointments, EXPECTED["appointments"], strict=True):
        assert (got.title, got.date.isoformat(), got.time) == (want["title"], want["date"], want["time"])

    # Code flags what a nurse should double-check: month arithmetic and the computed visit date.
    assert set(uncertain) == {"medications.1.end_date", "medications.2.end_date", "appointments.0.date"}
    assert "counted from discharge" in uncertain["appointments.0.date"]


def test_sos_medicine_has_no_times_and_keeps_its_rule() -> None:
    draft, uncertain = build_draft(shwetha_reading(), registered_name="Shwetha (synthetic)", today=TODAY)
    paracetamol = draft["medications"][3]
    assert paracetamol["times"] == [] and paracetamol["end_date"] is None
    assert "SOS" in paracetamol["instructions"]
    assert not any(k.startswith("medications.3") for k in uncertain)


@pytest.mark.parametrize(
    ("medicine", "times", "flagged"),
    [
        (med("A", "BD"), ["08:00", "20:00"], True),  # abbreviation: check the hours
        (med("A", "HS"), ["20:00"], True),
        (med("A", "two puffs whenever"), [], True),  # cannot schedule
        (med("A", "2-0-2", pattern="2-0-2"), ["08:00", "20:00"], True),  # two tablets at a time?
        (med("A", "1-0-1", pattern="1 - 0 - 1"), ["08:00", "20:00"], False),
    ],
)
def test_frequency_to_times(medicine: ReadMedication, times: list[str], flagged: bool) -> None:
    reading = shwetha_reading(medications=[medicine])
    draft, uncertain = build_draft(reading, registered_name="Shwetha", today=TODAY)
    assert draft["medications"][0]["times"] == times
    assert ("medications.0.times" in uncertain) is flagged


def test_flags_wrong_patient_missing_dates_and_unreadable() -> None:
    reading = shwetha_reading(
        patient_name="Kavitha R",
        delivery=ReadDelivery(type="unknown"),
        medications=[med("Iron", "0-0-1", pattern="0-0-1", confidence=0.4)],
        unreadable=["dose of medicine 1 is smudged"],
    )
    draft, uncertain = build_draft(reading, registered_name="Shwetha", today=TODAY)
    assert "are these her papers" in uncertain["mother_name"]
    assert {"delivery.date", "delivery.discharge_date", "delivery.type", "medications.0.name",
            "medications.0.end_date"} <= set(uncertain)  # fmt: skip
    assert "dose of medicine 1 is smudged" in uncertain.values()
    assert draft["medications"][0]["start_date"] == TODAY.isoformat()  # no discharge date: today


def test_plan_draft_validation_errors_use_field_keys() -> None:
    from pydantic import ValidationError

    from app.pipelines.discharge import errors_by_field

    bad = {"mother_name": "S", "delivery": {"date": "", "type": "vaginal", "discharge_date": "2026-12-11"},
           "medications": [{"name": "Labetalol", "dose": "1 tablet", "times": "8 pm"}],
           "appointments": [{"title": "Check", "date": "2026-12-18", "time": "25:00"}]}  # fmt: skip
    with pytest.raises(ValidationError) as exc:
        PlanDraft.model_validate(bad)
    errors = errors_by_field(exc.value)
    assert errors["delivery.date"] == "Required"
    assert "8 pm" in errors["medications.0.times"]
    assert "25:00" in errors["appointments.0.time"]


def test_form_to_draft_drops_removed_and_blank_rows() -> None:
    form = {
        "mother_name": ["Shwetha"], "delivery.date": ["2026-12-09"], "risk_factors": ["a\nb"],
        "medications.0.name": ["Labetalol"], "medications.0.remove": ["1"],
        "medications.1.name": ["Iron"], "medications.1.times": ["20:00"],
        "medications.1000.name": [""], "medications.1000.dose": [""], "medications.1000.start_date": ["2026-12-11"],
        "medications.1001.name": ["Vitamin D"],
        "appointments.0.kind": ["other"], "appointments.0.title": ["Check"],
    }  # fmt: skip
    draft, renumbered = form_to_draft(form)
    assert [m["name"] for m in draft["medications"]] == ["Iron", "Vitamin D"]
    assert renumbered["medications"] == {1: 0, 1001: 1}
    assert draft["appointments"] == [{"kind": "other", "title": "Check"}]
    assert draft["risk_factors"] == "a\nb"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("98450 12345", "+919845012345"), ("919845012345", "+919845012345"),
     ("+91 98450-12345", "+919845012345"), ("12345", None), ("", None)],
)  # fmt: skip
def test_normalise_phone(raw: str, expected: str | None) -> None:
    assert normalise_phone(raw) == expected


# ---------------------------------------------------------------- through the graph and the dashboard


def _start_sample(client: TestClient) -> int:
    r = client.post("/dashboard/discharge/sample", follow_redirects=False)
    assert r.status_code == 303
    return int(r.headers["location"].rsplit("/", 1)[1])


def _approve_form(**overrides: str) -> dict[str, str]:
    form = {
        "mother_name": "Shwetha (synthetic)",
        "delivery.date": "2026-12-09", "delivery.type": "vaginal", "delivery.discharge_date": "2026-12-11",
        "delivery.hospital": "Synthetic District Hospital, Tumakuru", "delivery.baby_birth_weight_g": "3100",
        "medications.0.name": "Labetalol 100 mg", "medications.0.dose": "1 tablet",
        "medications.0.times": "08:00, 20:00", "medications.0.start_date": "2026-12-11",
        "medications.0.end_date": "2026-12-24",
        "medications.1.name": "Paracetamol 500 mg", "medications.1.dose": "1 tablet",
        "medications.1.times": "", "medications.1.instructions": "SOS for pain",
        "appointments.0.kind": "stitch_check", "appointments.0.title": "Episiotomy wound check",
        "appointments.0.date": "2026-12-18", "appointments.0.time": "", "appointments.0.location": "OPD 2",
        "appointments.1.kind": "postnatal_6_week", "appointments.1.title": "6-week postnatal check-up",
        "appointments.1.date": "2027-01-20", "appointments.1.time": "10:00",
        "risk_factors": "Gestational hypertension\nModerate anaemia",
        "instructions": "Sitz bath twice daily", "warning_signs": "Heavy bleeding\nFever",
        "verified_by": "S. Kavya, staff nurse (synthetic)", "confirm": "yes",
    }  # fmt: skip
    form.update(overrides)
    return form


def _shwetha(session: Session) -> tuple[Mother, CarePlan]:
    mother = session.exec(select(Mother).where(Mother.phone == SAMPLE_MOTHER[1])).one()
    plan = session.exec(select(CarePlan).where(CarePlan.mother_id == mother.id)).one()
    session.refresh(mother)
    session.refresh(plan)
    return mother, plan


def _outbound_to(session: Session, phone: str) -> list[Message]:
    return list(session.exec(
        select(Message).where(Message.phone == phone, Message.direction == Direction.outbound)
    ).all())  # fmt: skip


def test_upload_reads_then_waits_for_review(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.papers = shwetha_reading()
    plan_id = _start_sample(client)

    mother, plan = _shwetha(session)
    assert mother.status == MotherStatus.pending
    assert plan.status == PlanStatus.draft and len(plan.source_photos) == 2
    assert all(Path(p).exists() for p in plan.source_photos)
    assert waiting_for_review(plan_id)  # graph paused at interrupt()

    # Both photos went to Gemini, shrunk and re-encoded as JPEG.
    content = fake_llm.papers_inputs[0][0].content
    assert [b["type"] for b in content] == ["text", "image", "image"]

    # Nothing reaches her, and the agent never sees an unverified plan.
    assert _outbound_to(session, mother.phone) == []
    assert verified_plan_json(session, mother.id) is None
    assert session.exec(select(Medication).where(Medication.mother_id == mother.id)).all() == []

    page = client.get(f"/dashboard/plans/{plan_id}").text
    assert "Check every field against the photos" in page and "Labetalol 100 mg" in page
    assert 'class="f flag"' in page  # uncertain fields highlighted
    assert client.get(f"/dashboard/plans/{plan_id}/photos/0").status_code == 200


def test_approve_creates_plan_deletes_photos_and_asks_consent(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.papers = shwetha_reading()
    plan_id = _start_sample(client)
    photos = [Path(p) for p in _shwetha(session)[1].source_photos]

    r = client.post(f"/dashboard/plans/{plan_id}/approve", data=_approve_form())
    assert r.status_code == 204 and r.headers["HX-Redirect"] == f"/dashboard/plans/{plan_id}"

    mother, plan = _shwetha(session)
    assert plan.status == PlanStatus.verified
    assert plan.verified_by == "S. Kavya, staff nurse (synthetic)" and plan.verified_at
    assert plan.source_photos == [] and not any(p.exists() for p in photos)
    assert (mother.delivery_date, mother.delivery_type) == (date(2026, 12, 9), DeliveryType.vaginal)
    assert mother.status == MotherStatus.pending  # active only after she says YES (Phase 6)

    meds = session.exec(select(Medication).where(Medication.care_plan_id == plan.id).order_by(col(Medication.id))).all()
    assert [(m.name, m.times, m.end_date) for m in meds] == [
        ("Labetalol 100 mg", ["08:00", "20:00"], date(2026, 12, 24)),
        ("Paracetamol 500 mg", [], None),
    ]
    appts = session.exec(select(Appointment).where(Appointment.care_plan_id == plan.id).order_by(col(Appointment.id))).all()
    assert [(a.title, a.scheduled_date, a.scheduled_time) for a in appts] == [
        ("Episiotomy wound check", date(2026, 12, 18), None),
        ("6-week postnatal check-up", date(2027, 1, 20), time(10, 0)),
    ]

    (consent,) = _outbound_to(session, mother.phone)
    assert consent.kind == MessageKind.consent and consent.service_initiated
    assert consent.body == replies.consent_request("Shwetha (synthetic)", "Synthetic District Hospital, Tumakuru")
    assert "YES" in consent.body and "108" in consent.body

    assert verified_plan_json(session, mother.id) is not None  # now the agent may use it
    actions = [a.action for a in session.exec(select(AuditLog).order_by(col(AuditLog.id))).all()]
    assert actions[-4:] == ["discharge.uploaded", "discharge.read", "plan.verified", "consent.requested"]
    entry = session.exec(select(AuditLog).where(AuditLog.action == "plan.verified")).one()
    assert entry.actor == "health_worker:S. Kavya, staff nurse (synthetic)"
    assert entry.detail["edited_by_reviewer"] is True  # the nurse's form differs from the reading

    assert client.get(f"/dashboard/plans/{plan_id}/photos/0").status_code == 404
    assert "Verified" in client.get(f"/dashboard/plans/{plan_id}").text
    assert not waiting_for_review(plan_id)


def test_invalid_form_shows_errors_and_changes_nothing(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.papers = shwetha_reading()
    plan_id = _start_sample(client)

    form = _approve_form(**{"medications.0.times": "8 pm", "verified_by": "", "confirm": ""})
    r = client.post(f"/dashboard/plans/{plan_id}/approve", data=form)
    assert r.status_code == 200
    assert "Please fix the fields marked in red" in r.text
    assert "&#39;8 pm&#39; is not a 24-hour time" in r.text or "'8 pm' is not a 24-hour time" in r.text
    assert "Enter your name and role" in r.text and "Tick the box" in r.text
    assert 'value="8 pm"' in r.text  # her edits are kept

    _, plan = _shwetha(session)
    assert plan.status == PlanStatus.draft and waiting_for_review(plan_id)
    assert _outbound_to(session, SAMPLE_MOTHER[1]) == []


def test_reject_sends_nothing_and_deletes_photos(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.papers = shwetha_reading()
    plan_id = _start_sample(client)
    photos = [Path(p) for p in _shwetha(session)[1].source_photos]

    r = client.post(f"/dashboard/plans/{plan_id}/reject", data={"reason": "wrong patient", "verified_by": "Kavya"})
    assert r.status_code == 204

    mother, plan = _shwetha(session)
    assert plan.status == PlanStatus.rejected and plan.source_photos == []
    assert not any(p.exists() for p in photos)
    assert _outbound_to(session, mother.phone) == []
    assert session.exec(select(Medication).where(Medication.mother_id == mother.id)).all() == []
    entry = session.exec(select(AuditLog).where(AuditLog.action == "plan.rejected")).one()
    assert entry.detail["reason"] == "wrong patient"

    # New papers can be uploaded for her after a rejection.
    assert client.post("/dashboard/discharge/sample", follow_redirects=False).status_code == 303


def test_gemini_failure_then_retry(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    fake_llm.fail_papers = True
    plan_id = _start_sample(client)
    _, plan = _shwetha(session)
    assert plan.extraction == {"error": "Gemini is busy right now (503). Try again in a minute."}
    assert not waiting_for_review(plan_id)
    assert "Try again" in client.get(f"/dashboard/plans/{plan_id}").text

    fake_llm.fail_papers = False
    fake_llm.papers = shwetha_reading()
    assert client.post(f"/dashboard/plans/{plan_id}/retry").status_code == 204
    _, plan = _shwetha(session)
    assert "draft" in plan.extraction and waiting_for_review(plan_id)


def test_pause_survives_a_server_restart(client: TestClient, session: Session, fake_llm: FakeChatModel) -> None:
    fake_llm.papers = shwetha_reading()
    plan_id = _start_sample(client)
    get_discharge_graph.cache_clear()  # simulate a restart: new graph, new DB connection
    get_checkpointer.cache_clear()

    assert waiting_for_review(plan_id)
    final = PlanDraft.model_validate(_approve_form_as_draft())
    assert decide(plan_id, {"action": "approve", "plan": final.model_dump(mode="json"),
                            "verified_by": "Kavya"}) == "approved"  # fmt: skip
    with pytest.raises(ValueError, match="not waiting for review"):
        decide(plan_id, {"action": "approve", "plan": final.model_dump(mode="json"), "verified_by": "Kavya"})


def _approve_form_as_draft() -> dict[str, Any]:
    return form_to_draft({k: [v] for k, v in _approve_form().items()})[0]


def test_existing_verified_mother_is_refused(client: TestClient, session: Session) -> None:
    from data.synthetic.seed import LAKSHMI_PHONE

    r = client.post(
        "/dashboard/discharge",
        data={"name": "Lakshmi", "phone": LAKSHMI_PHONE.removeprefix("+91")},
        files={"photos": ("p.jpg", (SAMPLE_DIR / "shwetha_summary.jpg").read_bytes(), "image/jpeg")},
    )
    assert r.status_code == 409 and "already has a verified plan" in r.text


def test_upload_rejects_non_images(client: TestClient, session: Session) -> None:
    r = client.post(
        "/dashboard/discharge",
        data={"name": "Asha", "phone": "9000000004"},
        files={"photos": ("p.jpg", b"not an image", "image/jpeg")},
    )
    assert r.status_code == 415 and "not a readable image" in r.text
    assert session.exec(select(Mother).where(Mother.phone == "+919000000004")).first() is None


def test_sample_photo_route_serves_only_the_samples(client: TestClient) -> None:
    assert client.get("/dashboard/sample/shwetha_summary.jpg").status_code == 200
    assert client.get("/dashboard/sample/shwetha_expected.json").status_code == 404
    assert client.get("/dashboard/sample/..%2F..%2F.env").status_code == 404


def test_pending_mother_pause_says_not_started(
    client: TestClient, session: Session, fake_llm: FakeChatModel
) -> None:
    fake_llm.papers = shwetha_reading()
    _start_sample(client)
    client.post("/simulator/send", data={"phone": SAMPLE_MOTHER[1], "text": "PAUSE"})
    (reply,) = _outbound_to(session, SAMPLE_MOTHER[1])
    assert reply.body == replies.NOT_STARTED


def test_dashboard_lists_mothers(client: TestClient, fake_llm: FakeChatModel) -> None:
    fake_llm.papers = shwetha_reading()
    _start_sample(client)
    page = client.get("/dashboard").text
    assert "Lakshmi" in page and "Shwetha (synthetic)" in page and "needs review" in page
    assert client.get("/", follow_redirects=False).headers["location"] == "/dashboard"
    assert "Coming in v2" in client.get("/dashboard/discharge/new").text


# ---------------------------------------------------------------- fallback model for paper reading


def test_falls_back_to_second_model_when_main_is_busy(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_model", "main-model")
    monkeypatch.setattr(settings, "gemini_papers_fallback_model", "backup-model")
    busy, backup = FakeChatModel(fail_papers=True), FakeChatModel(papers=shwetha_reading())
    asked: list[str] = []

    def factory(**kwargs: Any) -> FakeChatModel:
        asked.append(kwargs["model"])
        return {"main-model": busy, "backup-model": backup}[kwargs["model"]]

    monkeypatch.setattr("app.pipelines.discharge.get_chat_model", factory)
    plan_id = _start_sample(client)

    assert asked == ["main-model", "backup-model"]
    _, plan = _shwetha(session)
    assert plan.extraction["model"] == "backup-model" and waiting_for_review(plan_id)


def test_no_fallback_without_api_key(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.llm import LLMUnavailable

    asked: list[str] = []

    def factory(**kwargs: Any) -> FakeChatModel:
        asked.append(kwargs["model"])
        raise LLMUnavailable("GEMINI_API_KEY is not set in .env")

    monkeypatch.setattr("app.pipelines.discharge.get_chat_model", factory)
    _start_sample(client)
    assert len(asked) == 1
    _, plan = _shwetha(session)
    assert plan.extraction == {"error": "Gemini is not configured (no API key in .env)."}
