"""Stale reads and mixed offsets that the single-request tests do not reach."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from opspilot.actions import approve, create_pending, reject
from opspilot.api import create_app
from opspilot.change_approval import Signoff, record_signoff
from opspilot.correlate import EvidenceEvent, correlate
from opspilot.storage import (
    AlertEvent,
    BackupJob,
    ChangeRequest,
    ChangeReview,
    DeployEvent,
    Incident,
    PendingAction,
)


def file_engine(tmp_path, *models):
    engine = create_engine(f"sqlite:///{tmp_path / 'ops.db'}")
    for model in models:
        model.__table__.create(engine)
    return engine


@pytest.mark.parametrize("second", [approve, reject])
def test_a_stale_reader_cannot_decide_an_action_twice(tmp_path, monkeypatch, second) -> None:
    monkeypatch.setenv("OPSPILOT_APPROVAL_TOKEN", "test-secret")
    engine = file_engine(tmp_path, Incident, ChangeRequest, PendingAction)
    with Session(engine) as session:
        session.add(Incident(number="INC9002", short_description="x", cmdb_ci="payments",
                             work_notes="original", close_notes="", state="new"))
        session.commit()
        action_id = create_pending(session, "ticket_update", "INC9002", {"text": "once"}).id
    with Session(engine, expire_on_commit=False) as first, Session(engine) as late:
        held = late.get(PendingAction, action_id)  # read before the decision, still cached
        assert held.status == "pending"
        approve(action_id, session=first, token="test-secret", approver="a")
        with pytest.raises(HTTPException) as refused:
            second(action_id, session=late, token="test-secret", approver="b")
        assert refused.value.status_code == 409
    with Session(engine) as session:
        assert session.get(Incident, "INC9002").work_notes == "original\nonce"
        row = session.get(PendingAction, action_id)
        assert (row.status, row.decided_by) == ("approved", "a")


def test_a_stale_reader_does_not_drop_another_signoff(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPSPILOT_APPROVAL_TOKEN", "test-secret")
    engine = file_engine(tmp_path, ChangeReview, AlertEvent, DeployEvent)
    start = datetime(2026, 10, 11, 1, tzinfo=UTC)
    with Session(engine) as session:
        session.add(ChangeReview(change_id="CHG1001", decision="NEEDS INFO", reasons=[],
                                 checklist={}, request={
            "change_id": "CHG1001", "service": "payments", "version": "v2",
            "window_start": start.isoformat(),
            "window_end": (start + timedelta(hours=1)).isoformat(),
            "description": "Deploy payment service", "test_evidence": ["t"], "signoffs": {}}))
        session.commit()
    with Session(engine, expire_on_commit=False) as first, Session(engine) as late:
        stale = late.get(ChangeReview, "CHG1001")  # keep a reference so it stays cached
        record_signoff("CHG1001", Signoff(role="qa", signer="Ada"), session=first,
                       token="test-secret")
        record_signoff("CHG1001", Signoff(role="owner", signer="Lin"), session=late,
                       token="test-secret")
        assert stale.request["signoffs"] == {"qa": "Ada", "owner": "Lin"}


def test_onset_ranking_compares_instants_not_offset_strings() -> None:
    singapore = timezone(timedelta(hours=8))
    early = EvidenceEvent("e1", "payments", "anomaly",
                          datetime(2026, 10, 11, 9, 0, tzinfo=singapore), "s1")
    late = EvidenceEvent("e2", "gateway", "anomaly",
                         datetime(2026, 10, 11, 1, 5, tzinfo=UTC), "s2")
    ranked = correlate(late, [late, early], dependencies={})["services"]
    assert [row["service"] for row in ranked] == ["payments", "gateway"]


def test_timeline_orders_mixed_offsets_and_one_notification_may_repeat_an_alert() -> None:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    for model in (AlertEvent, DeployEvent, BackupJob):
        model.__table__.create(engine)
    app = create_app()
    app.state.Session = sessionmaker(engine)
    alert = {"status": "firing", "fingerprint": "f1", "startsAt": "2026-10-11T01:00:00+00:30",
             "labels": {"alertname": "A", "service": "payments"}}
    with TestClient(app) as client:
        response = client.post("/api/alerts", json={"status": "firing", "alerts": [alert, alert]})
        assert response.status_code == 202
        with Session(engine) as session:
            session.add(DeployEvent(service="payments", version="v2", status="ok",
                                    occurred_at=datetime(2026, 10, 11, 0, 40), source_id="d1"))
            session.commit()
        events = client.get("/api/incidents/f1/timeline").json()["events"]
        assert [event["source_id"] for event in events] == ["alert:f1", "d1"]  # 00:30Z, then 00:40Z
        assert client.get("/api/incidents").json()["incidents"][0]["delivery_count"] == 2
