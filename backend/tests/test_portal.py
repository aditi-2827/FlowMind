"""Exercise the portal API with a fresh in-memory SQLite database per test."""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture
def portal(monkeypatch):
    # main creates tables on import. Isolate that operation as well as request sessions.
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("N8N_WEBHOOK_URL", "")
    monkeypatch.setenv("N8N_WEBHOOK_SECRET", "")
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
            Employee(id=10, username="admin", full_name="System Admin", hashed_password="unused",
                     role="admin", is_available=False, daily_capacity_minutes=0, skill_tier="admin"),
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
            token = create_access_token({"sub": "admin", "role": "admin"})
            client.headers["Authorization"] = f"Bearer {token}"
            yield client, sessions, AuditLog
    finally:
        engine.dispose()


def test_completion_releases_once_and_audits_real_changes(portal):
    client, _, _ = portal
    for state, workload in [("assigned", 100), ("in_progress", 100), ("in_review", 100),
                            ("completed", 69.3), ("completed", 69.3)]:
        headers = worker_headers("other" if state == "completed" else "worker")
        response = client.patch("/tasks/1/status", headers=headers, json={"status": state})
        assert response.status_code == 200
        assert response.json()["status"] == state
        assert response.json()["assigned_employee"]["current_workload_minutes"] == workload
    assert client.get("/employees").json()[1]["current_workload_minutes"] == 69.3
    logs = client.get("/audit-logs").json()
    assert [log["actor"] for log in logs] == ["other", "worker", "worker", "worker"]
    assert [log["event_type"] for log in logs] == [
        "TASK_STATUS_CHANGED", "TASK_STATUS_CHANGED", "REVIEWER_ASSIGNED", "TASK_STATUS_CHANGED",
    ]
    assert json.loads(logs[0]["details"]) == {
        "task_id": 1, "assigned_employee_id": 2,
        "old_status": "in_review", "new_status": "completed",
    }


def test_approval_clamps_workload(portal):
    client, _, _ = portal
    submit_for_review(client, 2)
    assert client.patch("/tasks/2/status", headers=worker_headers("other"), json={"status": "completed"}).status_code == 200
    assert client.get("/employees").json()[1]["current_workload_minutes"] == 0


@pytest.mark.parametrize("task_id,prior,target,code", [
    (99, None, "completed", 404), (1, None, "unknown", 400),
    (3, None, "completed", 400), (1, "in_progress", "assigned", 400),
    (1, "completed", "in_progress", 400), (1, "completed", "assigned", 400),
])
def test_rejected_changes_have_no_side_effects(portal, task_id, prior, target, code):
    client, _, _ = portal
    path = f"/tasks/{task_id}/status"
    if prior == "in_progress":
        assert client.patch(path, headers=worker_headers(), json={"status": prior}).status_code == 200
    elif prior == "completed":
        submit_for_review(client, task_id)
        assert client.patch(path, headers=worker_headers("other"), json={"status": prior}).status_code == 200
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
    assert client.get("/analytics").status_code == 401
    assert client.get("/auth/me").status_code == 401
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


def test_timing_and_repeat_transitions(portal):
    client, sessions, _ = portal
    from backend.app.models import Task

    start = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    with sessions.begin() as db:
        # Historical reviews may predate start-time tracking.
        db.get(Task, 2).created_at = start.replace(tzinfo=None)
        db.get(Task, 2).status = "in_review"
        db.get(Task, 2).reviewer_id = 1
    with patch("backend.app.routers.tasks.datetime") as clock:
        clock.now.return_value = start
        path = "/tasks/1/status"
        started = client.patch(path, headers=worker_headers(), json={"status": "in_progress"}).json()
        assert started["started_at"] == "2026-01-01T12:00:00Z"
        assert started["completed_at"] is started["actual_minutes"] is None
        clock.now.return_value = start + timedelta(seconds=91)
        assert client.patch(path, headers=worker_headers(), json={"status": "in_progress"}).json() == started
        assert client.patch(path, headers=worker_headers(), json={"status": "in_review"}).status_code == 200
        done = client.patch(path, headers=worker_headers("other"), json={"status": "completed"}).json()
        assert done["actual_minutes"] == 1.52
        assert done["completed_at"] == "2026-01-01T12:01:31Z"
        clock.now.return_value = start + timedelta(minutes=5)
        assert client.patch(path, headers=worker_headers("other"), json={"status": "completed"}).json() == done
        legacy = client.patch("/tasks/2/status", headers=worker_headers("other"), json={"status": "completed"}).json()
        assert legacy["started_at"] is None
        assert legacy["actual_minutes"] == 5
    listed = {t["id"]: t for t in client.get("/tasks").json()}
    for field in ("started_at", "completed_at", "actual_minutes"):
        assert listed[1][field] == done[field]


def test_analytics_without_completion_times(portal):
    client, sessions, _ = portal
    from backend.app.models import Task

    for completed in (0, 1):
        if completed:
            with sessions.begin() as db:
                db.get(Task, 1).status = "completed"
        report = client.get("/analytics").json()
        assert report["task_counts"]["completed"] == completed
        assert report["delivery_metrics"]["on_time_rate_pct"] is None
        assert report["duration_accuracy"] == {
            "avg_estimated_minutes": 65.23, "avg_actual_minutes": None,
            "mae_minutes": None, "predicted_vs_actual": [],
        }


def test_delivery_accuracy_and_workload(portal):
    client, sessions, _ = portal
    from backend.app.models import Employee, Task

    deadline = datetime(2020, 1, 1)
    with sessions.begin() as db:
        for task in db.query(Task):
            task.suggested_deadline_utc = deadline
            if task.id in (1, 2):
                task.status = "completed"
                task.completed_at = deadline + timedelta(seconds=task.id - 1)
                task.actual_minutes = 40.7 if task.id == 1 else 130
        db.get(Task, 1).predicted_tier = "Critical"
        db.get(Employee, 1).is_available = False
        db.get(Employee, 2).current_workload_minutes = 384
    report = client.get("/analytics").json()
    assert report["task_counts"] == {
        "total": 3, "assigned": 0, "in_progress": 0, "completed": 2,
        "unassigned": 1, "overdue_active": 1, "in_review": 0, "backlog": 0, "blocked_active": 0,
    }
    assert report["delivery_metrics"] == {
        "on_time_completed": 1, "late_completed": 1,
        "on_time_rate_pct": 50, "avg_confidence_pct": 80,
    }
    accuracy = report["duration_accuracy"]
    assert accuracy["mae_minutes"] == 15
    assert accuracy["avg_actual_minutes"] == 85.35
    assert [(t["task_id"], t["on_time"]) for t in accuracy["predicted_vs_actual"]] == [
        (2, False), (1, True),
    ]
    assert report["tier_distribution"] == [
        {"tier": "Basic", "count": 2}, {"tier": "Critical", "count": 1},
    ]
    assert report["workload_summary"] == {
        "avg_utilization_pct": 40, "available_employees": 1,
        "unavailable_employees": 1, "near_capacity_employees": 1,
    }
    worker, other = report["per_employee"]
    assert worker["completed_count"] == 2
    assert worker["on_time_completed"] == worker["late_completed"] == 1
    assert worker["on_time_rate_pct"] == 50
    assert worker["avg_actual_minutes"] == 85.35
    assert other["on_time_rate_pct"] is None


def worker_headers(username="worker"):
    from backend.app.auth import create_access_token

    # An outdated role claim must never override the database.
    token = create_access_token({"sub": username, "role": "admin"})
    return {"Authorization": f"Bearer {token}"}


def submit_for_review(client, task_id, username="worker"):
    for state in ("in_progress", "in_review"):
        result = client.patch(f"/tasks/{task_id}/status", headers=worker_headers(username),
                              json={"status": state})
        assert result.status_code == 200
        assert result.json()["status"] == state


def test_admin_only_routes(portal):
    client, _, _ = portal
    headers = worker_headers()
    for url in ("/employees", "/analytics", "/audit-logs"):
        assert client.get(url).status_code == 200
        response = client.get(url, headers=headers)
        assert response.status_code == 403
        assert response.json()["detail"] == "Admin access required"
    payload = {"title": "Index", "description": "Add index", "category": "api"}
    url = "/tasks/create-and-assign"
    assert client.post(url, headers=headers, json=payload).status_code == 403
    with patch("backend.app.routers.tasks.classify_task") as classify, \
            patch("backend.app.routers.tasks.estimate_task_duration") as estimate, \
            patch("backend.app.routers.tasks.trigger_task_webhook", return_value=False):
        classify.return_value.predicted_tier = "Moderate"
        classify.return_value.confidence = 0.9
        estimate.return_value.estimated_minutes = 20
        estimate.return_value.suggested_deadline_utc = datetime.now(timezone.utc)
        response = client.post(url, json=payload)
    assert response.status_code == 201
    assert response.json()["assigned_employee"]["username"] == "worker"


def test_employee_task_scope_and_peer_approval(portal):
    from backend.app.models import Task

    client, sessions, _ = portal
    with sessions.begin() as db:
        db.get(Task, 2).assigned_employee_id = 1
    headers = worker_headers()
    assert len(client.get("/tasks").json()) == 3
    assert [t["id"] for t in client.get("/tasks", headers=headers).json()] == [1]
    for task_id in (2, 3):
        response = client.patch(f"/tasks/{task_id}/status", headers=headers, json={"status": "assigned"})
        assert response.status_code == 403
    assert client.get("/audit-logs").json() == []
    assert client.patch("/tasks/1/status", headers=headers, json={"status": "in_progress"}).status_code == 200
    submit_for_review(client, 2, "other")
    assert client.patch("/tasks/2/status", headers=worker_headers(), json={"status": "completed"}).status_code == 200


def test_profile_and_admin_exclusion(portal):
    from backend.app.models import Employee, Task
    from backend.app.services.assignment_service import select_best_employee

    client, sessions, _ = portal
    profile = client.get("/auth/me", headers=worker_headers()).json()
    assert profile == {
        "id": 2, "username": "worker", "full_name": "Test Worker", "role": "employee",
        "skill_tier": "intermediate", "specializations": "api", "current_workload_minutes": 100,
        "daily_capacity_minutes": 480, "is_available": True,
    }
    admin = client.get("/auth/me").json()
    assert admin["role"] == "admin" and not admin["is_available"]
    assert admin["current_workload_minutes"] == admin["daily_capacity_minutes"] == 0
    with sessions.begin() as db:
        account = db.get(Employee, 10)
        account.is_available = True
        account.skill_tier = "senior"
        account.daily_capacity_minutes = 480
        assert select_best_employee([account], "Critical", 10)[0] is None
        db.get(Task, 1).suggested_deadline_utc = datetime(2020, 1, 1)
        db.get(Task, 2).status = "in_progress"
        db.get(Task, 2).suggested_deadline_utc = datetime(2099, 1, 1)
    assert [e["id"] for e in client.get("/employees").json()] == [1, 2]
    report = client.get("/analytics").json()
    assert report["workload_summary"]["available_employees"] == 2
    assert [e["employee_id"] for e in report["per_employee"]] == [2, 1]
    worker = report["per_employee"][0]
    assert worker["assigned_count"] == 2 and worker["overdue_active_count"] == 1
    assert worker["utilization_pct"] == 20.83
    assert worker["avg_estimated_minutes"] == 90.35


def test_signup_cannot_grant_admin(portal):
    client, _, _ = portal
    credentials = {"username": "newuser", "password": "test-password"}
    response = client.post("/auth/signup", json={**credentials, "full_name": "New User", "role": "admin"})
    assert response.status_code == 201
    login = client.post("/auth/login", data=credentials).json()
    assert login["role"] == "employee" and login["token_type"] == "bearer"
    assert login["username"] == "newuser" and login["full_name"] == "New User"
    headers = {"Authorization": "Bearer " + login["access_token"]}
    assert client.get("/analytics", headers=headers).status_code == 403


def test_half_up_utilization(portal):
    from backend.app.models import Employee

    client, sessions, _ = portal
    with sessions.begin() as db:
        db.get(Employee, 2).current_workload_minutes = 399
    assert client.get("/analytics").json()["per_employee"][0]["utilization_pct"] == 83.13


@pytest.mark.parametrize("path", [
    "/audit-logs?limit=201", "/tasks?sprint_id=-1", "/analytics?sprint_id=-1",
    "/tasks?space_id=0", "/analytics?space_id=0",
])
def test_query_bounds(portal, path):
    assert portal[0].get(path).status_code == 422
