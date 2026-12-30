"""Exercise the portal API with a fresh in-memory SQLite database per test."""

import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture
def portal(monkeypatch):
    # main creates tables on import. Isolate that operation as well as request sessions.
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("SECRET_KEY", "isolated-portal-tests-only-0123456789")
    from backend.app.auth import create_access_token
    from backend.app.database import Base, get_db
    from backend.app.main import app
    from backend.app.models import AuditLog, Employee, Task

    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine)

    def test_db():
        with sessions() as session:
            yield session

    with sessions.begin() as db:
        db.add_all([
            Employee(id=2, username="worker", full_name="Test Worker", hashed_password="unused",
                     current_workload_minutes=100, specializations="api"),
            Employee(id=1, username="other", full_name="Other User", hashed_password="unused"),
        ])
        for number, minutes, owner in [(1, 30.7, 2), (2, 150, 2), (3, 15, None)]:
            db.add(Task(id=number, title="Test", description="Example task", predicted_tier="Basic",
                        classification_confidence=0.8, estimated_minutes=minutes,
                        suggested_deadline_utc=datetime(2030, 1, 1), assigned_employee_id=owner,
                        assignment_reason="Test", status="assigned" if owner else "unassigned"))

    monkeypatch.setitem(app.dependency_overrides, get_db, test_db)
    try:
        with TestClient(app) as client:
            token = create_access_token({"sub": "worker"})
            client.headers["Authorization"] = f"Bearer {token}"
            yield client, sessions, AuditLog
    finally:
        engine.dispose()


def test_completion_releases_once_and_audits_real_changes(portal):
    client, _, _ = portal
    for state, workload in [("assigned", 100), ("in_progress", 100),
                            ("completed", 69), ("completed", 69)]:
        response = client.patch("/tasks/1/status", json={"status": state})
        assert response.status_code == 200
        assert response.json()["status"] == state
        assert response.json()["assigned_employee"]["current_workload_minutes"] == workload
    assert client.get("/employees").json()[1]["current_workload_minutes"] == 69
    logs = client.get("/audit-logs").json()
    assert len(logs) == 2
    assert all(log["actor"] == "worker" and log["event_type"] == "TASK_STATUS_CHANGED"
               for log in logs)
    assert json.loads(logs[0]["details"]) == {
        "task_id": 1, "assigned_employee_id": 2,
        "old_status": "in_progress", "new_status": "completed",
    }


def test_direct_completion_clamps_workload(portal):
    client, _, _ = portal
    assert client.patch("/tasks/2/status", json={"status": "completed"}).status_code == 200
    assert client.get("/employees").json()[1]["current_workload_minutes"] == 0


@pytest.mark.parametrize("task_id,prior,target,code", [
    (99, None, "completed", 404), (1, None, "unknown", 400),
    (3, None, "completed", 400), (1, "in_progress", "assigned", 400),
    (1, "completed", "in_progress", 400), (1, "completed", "assigned", 400),
])
def test_rejected_changes_have_no_side_effects(portal, task_id, prior, target, code):
    client, _, _ = portal
    path = f"/tasks/{task_id}/status"
    if prior:
        assert client.patch(path, json={"status": prior}).status_code == 200
    paths = ["/tasks", "/employees", "/audit-logs"]
    before = [client.get(url).json() for url in paths]
    assert client.patch(path, json={"status": target}).status_code == code
    assert before == [client.get(url).json() for url in paths]


def test_employee_fields_and_order(portal):
    client, _, _ = portal
    rows = client.get("/employees").json()
    assert [row["id"] for row in rows] == [1, 2]
    assert set(rows[1]) == {"id", "username", "full_name", "skill_tier", "specializations",
                            "current_workload_minutes", "daily_capacity_minutes", "is_available"}


def test_recent_logs_and_limit(portal):
    client, sessions, log_model = portal
    with sessions.begin() as db:
        for i in range(51):
            db.add(log_model(event_type="TEST", actor="worker", details=str(i),
                             timestamp=datetime(2026, 1, 1) - timedelta(minutes=i)))
    logs = client.get("/audit-logs").json()
    assert [row["details"] for row in logs] == [str(i) for i in range(50)]
    assert client.get("/audit-logs?limit=2").json() == logs[:2]
    assert client.get("/audit-logs?limit=0").status_code == 422


def test_jwt_required(portal):
    client, _, _ = portal
    del client.headers["Authorization"]
    assert client.get("/employees").status_code == 401
    assert client.get("/audit-logs").status_code == 401
    assert client.patch("/tasks/1/status", json={"status": "completed"}).status_code == 401


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
@pytest.mark.parametrize("port", [3000, 5173])
def test_portal_preflight(portal, host, port):
    client, _, _ = portal
    origin = f"http://{host}:{port}"
    response = client.options("/tasks/1/status", headers={
        "Origin": origin, "Access-Control-Request-Method": "PATCH",
        "Access-Control-Request-Headers": "authorization,content-type",
    })
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"
