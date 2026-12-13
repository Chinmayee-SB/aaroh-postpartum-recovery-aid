"""The `seed --demo` history runs the app's real code and leaves the dashboard in the state the demo needs."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.models import Alert, Appointment, AppointmentStatus, DoctorQuestion, Message, Mother
from data.synthetic.demo_history import Scripted, build

IST = ZoneInfo("Asia/Kolkata")


def test_demo_history_builds_every_dashboard_state(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = Scripted()
    monkeypatch.setattr("app.pipelines.extract.get_chat_model", lambda **_: fake)
    monkeypatch.setattr("app.agent.graph.get_chat_model", lambda **_: fake)
    now = datetime.now(IST)

    build(client, fake, now.date(), now)

    pooja, ramya = (
        session.exec(select(Mother).where(Mother.phone == phone)).one()
        for phone in ("+910000000013", "+910000000015")
    )
    alerts = {a.rule_id: a for a in session.exec(select(Alert))}
    assert alerts["M-MOOD"].status == "resolved" and alerts["M-MOOD"].mother_id == pooja.id
    assert alerts["CALL-REQUEST"].status == "resolved" and alerts["CALL-REQUEST"].contacted_at
    assert alerts["VISIT-MISSED"].mother_id == ramya.id and alerts["VISIT-MISSED"].contacted_at
    assert alerts["M-FEVER"].status == "open" and alerts["M-FEVER"].mother_id == ramya.id

    missed = session.exec(select(Appointment).where(Appointment.status == AppointmentStatus.missed)).all()
    assert [a.mother_id for a in missed] == [ramya.id]
    assert ramya.checkin_every_days == 2  # five good answers in a row
    pdfs = session.exec(
        select(Message).where(Message.phone == pooja.phone, col(Message.attachment).endswith(".pdf"))
    ).all()
    assert len(pdfs) == 2  # her own copy and the one for her doctor
    assert len(session.exec(select(DoctorQuestion)).all()) == 1
