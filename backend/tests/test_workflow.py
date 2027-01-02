"""Workflow integration tests. The portal fixture supplies a private SQLite database."""
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.tests.test_portal import portal, submit_for_review, worker_headers


@pytest.fixture
def workflow(portal, monkeypatch):
    from backend.app.models import Employee, Space, Task
    from backend.app.routers import tasks
    from backend.app.services import n8n_service

    client, sessions, _ = portal
    with sessions.begin() as db:
        db.add(Space(id=1, key="ENG", name="Engineering", default_categories="backend,api"))
        db.add(Space(id=2, key="WEB", name="Web", default_categories="frontend"))
        db.get(Employee, 2).skill_tier = "senior"
        db.get(Employee, 1).is_available = False
        db.get(Task, 1).space_id = 1
        db.get(Task, 2).assigned_employee_id = 1
        db.get(Task, 2).space_id = 1

    def classify(title, description, category):
        return SimpleNamespace(predicted_tier=title, confidence=0.91)

    def estimate(title, description):
        return SimpleNamespace(estimated_minutes=200, suggested_deadline_utc=datetime.now(timezone.utc) + timedelta(hours=3))

    hook = Mock(wraps=n8n_service._send)
    monkeypatch.setattr(tasks, "classify_task", classify)
    monkeypatch.setattr(tasks, "estimate_task_duration", estimate)
    monkeypatch.setattr(n8n_service, "_send", hook)
    return client, sessions, hook


def intake(client, tier="Basic", path="backlog", **extra):
    result = client.post("/tasks/" + path, json={
        "title": tier, "description": "API issue", "category": "API", "work_type": "bug", **extra,
    })
    assert result.status_code == 201, result.text
    return result.json()


def workload(client):
    return [e["current_workload_minutes"] for e in client.get("/employees").json()]


def test_open_queue_order_and_capacity(workflow):
    from backend.app.models import Task

    client, sessions, _ = workflow
    now = datetime.now(timezone.utc)
    with sessions.begin() as db:
        for number, tier, category, space, minutes, age in [
            (4, "Critical", "css", 2, 30, 0),
            (5, "Basic", "API", None, 380.01, 0),
            (6, "Moderate", "sql", 1, 380, 0),
            (7, "Critical", "api", None, 133.45, 0),
            (8, "Critical", "Api", None, 20, 1),
            (9, "Critical", "API", None, 20, 1),
        ]:
            db.add(Task(id=number, title="Queue", description="Test", predicted_tier=tier,
                        category=category, space_id=space, estimated_minutes=minutes,
                        classification_confidence=0.9, created_at=now - timedelta(hours=age),
                        suggested_deadline_utc=now, status="unassigned", assignment_reason="Escalated"))
        db.get(Task, 2).status = "unassigned"  # Still owned, so not claimable.
    intake(client)
    result = client.get("/tasks/available", headers=worker_headers())
    assert result.status_code == 200
    rows = result.json()
    assert [t["id"] for t in rows] == [8, 9, 7, 6, 5, 4, 3]
    assert [t["domain_match"] for t in rows] == [True] * 5 + [False] * 2
    assert [t["id"] for t in rows if not t["has_capacity"]] == [5]
    assert all(t["status"] == "unassigned" and t["assigned_employee"] is None for t in rows)


@pytest.mark.parametrize("method,path,message", [
    ("GET", "/tasks/available", "Open queue claiming is for employees only."),
    ("POST", "/tasks/3/claim", "Administrator accounts cannot claim tasks."),
])
def test_claim_routes_require_employee(workflow, method, path, message):
    client, _, _ = workflow
    denied = client.request(method, path)
    assert denied.status_code == 403 and denied.json()["detail"] == message
    del client.headers["Authorization"]
    assert client.request(method, path).status_code == 401


def test_claim_fractional_reservation_and_conflicts(workflow):
    from backend.app.models import Task

    client, sessions, _ = workflow
    with sessions.begin() as db:
        task = db.get(Task, 3)
        task.estimated_minutes = 133.45
        task.reviewer_id = 2
    headers = worker_headers()
    result = client.post("/tasks/3/claim", headers=headers)
    assert result.status_code == 200
    task = result.json()
    assert task["status"] == "assigned" and task["assigned_employee"]["id"] == 2
    assert task["reviewer_id"] is task["reviewer"] is None
    assert task["assignment_reason"] == "Voluntarily claimed by Test Worker (senior)."
    assert task["assigned_employee"]["current_workload_minutes"] == 233.45
    assert client.get("/tasks/available", headers=headers).json() == []
    for task_id in (1, 3):
        conflict = client.post(f"/tasks/{task_id}/claim", headers=headers)
        assert conflict.status_code == 409
        assert conflict.json()["detail"] == "This task is no longer available to claim."
    assert client.post("/tasks/999/claim", headers=headers).status_code == 404
    assert workload(client) == [0, 233.45]
    event, = client.get("/audit-logs").json()
    assert event["actor"] == "worker" and event["event_type"] == "TASK_CLAIMED"
    details = json.loads(event["details"])
    assert details["task_id"] == 3 and details["assigned_employee_id"] == 2
    assert details["remaining_before"] == 380 and details["remaining_after"] == 246.55


def test_claim_requires_availability_and_exact_capacity(workflow):
    from backend.app.models import Task

    client, sessions, _ = workflow
    path = "/tasks/3/claim"
    paused = client.post(path, headers=worker_headers("other"))
    assert paused.status_code == 400
    assert paused.json()["detail"] == "Resume availability before claiming a new task."
    with sessions.begin() as db:
        db.get(Task, 3).estimated_minutes = 380.01
    denied = client.post(path, headers=worker_headers())
    assert denied.status_code == 400
    assert denied.json()["detail"] == (
        "Not enough remaining capacity to claim this task (380.00m free, 380.01m needed).")
    assert workload(client) == [0, 100]
    assert client.get("/audit-logs").json() == []
    with sessions.begin() as db:
        db.get(Task, 3).estimated_minutes = 380
    assert client.post(path, headers=worker_headers()).status_code == 200
    assert workload(client) == [0, 480]


def test_self_pause_preserves_work_and_reviews(workflow):
    client, _, _ = workflow
    submit_for_review(client, 2, "other")
    headers = worker_headers()
    before = client.get("/auth/me", headers=headers).json()
    tasks = client.get("/tasks", headers=headers).json()
    assert any(t["reviewer_id"] == before["id"] and t["status"] == "in_review" for t in tasks)
    result = client.patch("/auth/me/availability", headers=headers, json={"is_available": False})
    assert result.status_code == 200
    assert result.json() == {**before, "is_available": False}
    assert client.get("/auth/me", headers=headers).json() == result.json()
    assert client.get("/tasks", headers=headers).json() == tasks
    event = client.get("/audit-logs").json()[0]
    assert event["event_type"] == "EMPLOYEE_AVAILABILITY_CHANGED"
    assert event["actor"] == before["username"]
    assert json.loads(event["details"]) == {
        "employee_id": before["id"], "old_is_available": True, "is_available": False, "self_update": True,
    }


def test_self_resume_is_idempotent(workflow):
    client, _, _ = workflow
    headers = worker_headers()
    for value in (False, False, True, True):
        response = client.patch("/auth/me/availability", headers=headers, json={"is_available": value})
        assert response.status_code == 200
        assert response.json()["is_available"] is value
    assert client.get("/auth/me", headers=headers).json()["is_available"] is True
    events = client.get("/audit-logs").json()
    assert len(events) == 2
    assert json.loads(events[0]["details"])["old_is_available"] is False
    assert json.loads(events[0]["details"])["is_available"] is True


def test_admin_cannot_toggle_self(workflow):
    result = workflow[0].patch("/auth/me/availability", json={"is_available": True})
    assert result.status_code == 400
    assert result.json()["detail"] == "Administrator accounts cannot toggle task availability."


def test_self_availability_requires_login(workflow):
    client, _, _ = workflow
    del client.headers["Authorization"]
    assert client.patch("/auth/me/availability", json={"is_available": False}).status_code == 401


def test_employee_cannot_toggle_other_employee(workflow):
    client, _, _ = workflow
    result = client.patch("/employees/1/availability", headers=worker_headers(), json={"is_available": True})
    assert result.status_code == 403
    assert client.get("/employees").json()[0]["is_available"] is False


def test_routing_respects_self_availability(workflow):
    client, _, _ = workflow
    headers = worker_headers()
    assert client.patch("/auth/me/availability", headers=headers, json={"is_available": False}).is_success
    paused = intake(client, path="create-and-assign")
    assert paused["status"] == "unassigned" and paused["assigned_employee"] is None
    assert workload(client) == [0, 100]
    assert client.patch("/auth/me/availability", headers=headers, json={"is_available": True}).is_success
    resumed = intake(client, path="create-and-assign")
    assert resumed["assigned_employee"]["username"] == "worker"


@pytest.fixture
def peers(workflow):
    from backend.app.models import Employee

    client, sessions, _ = workflow
    with sessions.begin() as db:
        peer = db.get(Employee, 1)
        peer.is_available = True
        peer.specializations = "QA, Backend"
        db.add(Employee(id=3, username="third", full_name="Third User", hashed_password="unused",
                        skill_tier="senior", specializations="frontend"))
    return client, sessions


def test_peer_domain_and_sticky_review(peers):
    from backend.app.models import Employee

    client, sessions = peers
    submit_for_review(client, 1)
    task = next(t for t in client.get("/tasks").json() if t["id"] == 1)
    assert task["reviewer_id"] == task["reviewer"]["id"] == 1
    assert task["assigned_employee"]["id"] == 2
    with sessions.begin() as db:
        assert db.get(Employee, 1).role == "employee"
        db.get(Employee, 3).specializations = "api"
    path = "/tasks/1/status"
    assert client.patch(path, headers=worker_headers("other"), json={"status": "in_progress"}).status_code == 200
    result = client.patch(path, headers=worker_headers(), json={"status": "in_review"})
    assert result.json()["reviewer_id"] == 1
    events = [json.loads(e["details"]) for e in client.get("/tasks/1/activity").json()
              if e["event_type"] == "REVIEWER_ASSIGNED"]
    assert [e["basis"] for e in events] == ["domain match", "sticky re-review"]
    assert all(e["reviewer_name"] == "Other User" and e["reviewer_id"] == 1 for e in events)


def test_review_load_precedes_seniority(peers):
    from backend.app.models import Employee, Task

    client, sessions = peers
    with sessions.begin() as db:
        db.get(Employee, 3).specializations = "api"
        db.get(Task, 2).assigned_employee_id = 2
    submit_for_review(client, 1)
    submit_for_review(client, 2)
    reviewers = {t["id"]: t["reviewer_id"] for t in client.get("/tasks").json()}
    assert (reviewers[1], reviewers[2]) == (3, 1)


def test_peer_availability_and_no_eligible_peer(peers):
    from backend.app.models import Employee, Task
    from backend.app.services.assignment_service import select_peer_reviewer

    _, sessions = peers
    with sessions.begin() as db:
        task = db.get(Task, 1)
        task.reviewer_id = 1
        db.get(Employee, 1).is_available = False
        db.flush()
        assert select_peer_reviewer(db, task).id == 3
        db.get(Employee, 3).is_available = False
        db.flush()
        assert select_peer_reviewer(db, task).id == 1
        for peer_id in (1, 3):
            db.get(Employee, peer_id).role = "admin"
        db.flush()
        assert select_peer_reviewer(db, task) is None


@pytest.mark.parametrize("action", ["reassign", "backlog", "rollover"])
def test_review_cleared_on_ownership_change(peers, action):
    client, _ = peers
    if action == "rollover":
        sid = client.post("/sprints", json={"name": "Cycle"}).json()["id"]
        assert client.patch("/tasks/1/sprint", json={"sprint_id": sid}).is_success
        assert client.post(f"/sprints/{sid}/start").is_success
    submit_for_review(client, 1)
    assert next(t for t in client.get("/tasks").json() if t["id"] == 1)["reviewer_id"] == 1
    if action == "reassign":
        result = client.patch("/tasks/1/reassign", json={"employee_id": 1, "reason": "Handoff"})
        assert result.status_code == 200 and result.json()["assigned_employee"]["id"] == 1
    elif action == "backlog":
        assert client.patch("/tasks/1/sprint", json={"sprint_id": None}).is_success
    else:
        assert client.post(f"/sprints/{sid}/complete").is_success
    task = next(t for t in client.get("/tasks").json() if t["id"] == 1)
    assert task["reviewer_id"] is task["reviewer"] is None


@pytest.mark.parametrize("target", [1, 3], ids=["previous-reviewer", "third-party"])
def test_review_handoff_restarts_execution(peers, target):
    from backend.app.models import Employee, Task

    client, sessions = peers
    with sessions.begin() as db:
        db.get(Task, 1).estimated_minutes = 133.45
        db.get(Employee, 2).current_workload_minutes = Decimal("150.00")
    submit_for_review(client, 1)
    with sessions() as db:
        original = db.get(Task, 1)
        assert original.reviewer_id == 1 and original.started_at is not None

    result = client.patch("/tasks/1/reassign", json={"employee_id": target, "reason": "Handoff"})
    assert result.status_code == 200
    task = result.json()
    assert task["assigned_employee"]["id"] == target
    assert task["status"] == "assigned"
    assert task["reviewer_id"] is task["started_at"] is None
    with sessions() as db:
        assert db.get(Employee, 2).current_workload_minutes == Decimal("16.55")
        assert db.get(Employee, target).current_workload_minutes == Decimal("133.45")
    event, = [e for e in client.get("/tasks/1/activity").json() if e["event_type"] == "TASK_REASSIGNED"]
    details = json.loads(event["details"])
    assert (details["old_status"], details["new_status"]) == ("in_review", "assigned")

    submit_for_review(client, 1, task["assigned_employee"]["username"])
    review = next(t for t in client.get("/tasks").json() if t["id"] == 1)
    assert review["started_at"] and review["reviewer_id"] not in (None, target)
    result = client.patch("/tasks/1/status", headers=worker_headers(review["reviewer"]["username"]),
                          json={"status": "completed"})
    assert result.status_code == 200 and result.json()["status"] == "completed"
    with sessions() as db:
        assert db.get(Employee, target).current_workload_minutes == Decimal("0.00")


def test_same_owner_preserves_pending_review(peers):
    client, _ = peers
    submit_for_review(client, 1)
    before = next(t for t in client.get("/tasks").json() if t["id"] == 1)
    assert before["status"] == "in_review" and before["reviewer_id"] == 1 and before["started_at"]
    loads = workload(client)
    events = client.get("/tasks/1/activity").json()
    result = client.patch("/tasks/1/reassign", json={"employee_id": 2, "reason": "Same owner"})
    assert result.status_code == 200 and result.json() == before
    assert workload(client) == loads
    assert client.get("/tasks/1/activity").json() == events


def test_peer_collaboration_and_inbox(peers):
    client, _ = peers
    submit_for_review(client, 1)
    peer, third = worker_headers("other"), worker_headers("third")
    for headers, allowed in [(peer, True), (third, False)]:
        assert (1 in {t["id"] for t in client.get("/tasks", headers=headers).json()}) == allowed
        assert client.get("/spaces", headers=headers).json()[0]["in_review_count"] == int(allowed)
        items = [i for i in client.get("/notifications", headers=headers).json()["items"] if i["task_id"] == 1]
        assert len(items) == int(allowed)
        if allowed:
            assert items[0]["kind"] == "peer_review_requested"
            assert "FM-1" in items[0]["message"] and "Test Worker" in items[0]["message"]
        post = client.post("/tasks/1/comments", headers=headers, json={"body": "Review feedback"})
        assert post.status_code == (201 if allowed else 403)
        for suffix in ("comments", "activity"):
            response = client.get("/tasks/1/" + suffix, headers=headers)
            assert response.status_code == (200 if allowed else 403)
            if allowed:
                assert response.json()
    assert client.patch("/tasks/1/blocker", headers=peer, json={"is_blocked": False}).status_code == 403
    assert client.patch("/tasks/1/status", headers=peer, json={"status": "in_progress"}).is_success
    assert not any(i["task_id"] == 1 for i in client.get("/notifications", headers=peer).json()["items"])


def test_existing_and_new_tasks_have_null_reviewer(workflow):
    client, _, _ = workflow
    existing = client.get("/tasks").json()
    assert existing
    backlog = intake(client)
    assigned = intake(client, path="create-and-assign")
    started = client.patch("/tasks/1/status", headers=worker_headers(), json={"status": "in_progress"})
    assert started.status_code == 200
    for task in [*existing, backlog, assigned, started.json()]:
        assert task["reviewer_id"] is None
        assert task["reviewer"] is None


def test_reviewer_and_assignee_resolve_independently(workflow):
    from backend.app.models import Employee, Task

    client, sessions, _ = workflow
    with sessions.begin() as db:
        db.get(Task, 1).reviewer = db.get(Employee, 1)
    with sessions() as db:
        task = db.get(Task, 1)
        assert task.assigned_employee.id == task.assigned_employee_id == 2
        assert task.reviewer.id == task.reviewer_id == 1
    result = next(t for t in client.get("/tasks").json() if t["id"] == 1)
    assert result["reviewer"]["id"] == result["reviewer_id"] == 1
    assert result["assigned_employee"]["id"] == 2
    assert result["reviewer"].keys() == result["assigned_employee"].keys()


def test_intake_and_scoped_spaces(workflow):
    client, _, hook = workflow
    task = intake(client)
    assert task["space_id"] == 1 and task["sprint_id"] is None
    assert task["work_type"] == "bug" and task["status"] == "backlog"
    assert task["confidence_score"] == 0.91 and task["estimated_minutes"] == 200
    assert task["assigned_employee"] is None and task["suggested_deadline_utc"].endswith("Z")
    assert workload(client) == [0, 100] and not hook.called
    assert client.get("/tasks?backlog_only=true&space_id=1").json() == [
        {k: v for k, v in task.items() if k != "confidence_score"}]
    assert client.get("/analytics?space_id=1").json()["task_counts"]["backlog"] == 1
    eng, web = client.get("/spaces").json()
    assert eng["backlog_count"] == 1 and eng["active_count"] == 2 and web["active_count"] == 0
    scoped = client.get("/spaces", headers=worker_headers()).json()[0]
    assert scoped["active_count"] == 1 and scoped["backlog_count"] == 0
    assert client.get("/audit-logs").json()[0]["event_type"] == "TASK_CREATED_BACKLOG"


def test_sprint_priority_capacity_and_rollover(workflow):
    client, _, hook = workflow
    first = client.post("/sprints", json={"name": "First"}).json()
    sid = first["id"]
    url = f"/sprints/{sid}"
    low = intake(client)
    assert client.patch(f"/tasks/{low['id']}/sprint", json={"sprint_id": sid}).status_code == 200
    high = intake(client, "Critical", sprint_id=sid)
    assert client.post(url + "/complete").status_code == 400
    result = client.post(url + "/start").json()
    assert result["assigned_count"] == result["escalated_count"] == 1
    assert [t["id"] for t in result["tasks"]] == [high["id"], low["id"]]
    assert sorted(call.args[0]["event"] for call in hook.call_args_list) == ["TASK_ASSIGNED", "TASK_ESCALATED"]
    assert [t["n8n_last_event"] for t in result["tasks"]] == ["TASK_ASSIGNED", "TASK_ESCALATED"]
    assert workload(client) == [0, 300]
    assert client.post(url + "/start").status_code == 400
    second = client.post("/sprints", json={"name": "Second"}).json()
    assert client.post(f"/sprints/{second['id']}/start").status_code == 400
    fast = intake(client, path="create-and-assign")
    assert fast["sprint_id"] == sid and fast["status"] == "unassigned"
    assert client.patch("/tasks/1/sprint", json={"sprint_id": sid}).status_code == 200
    submit_for_review(client, 1)
    assert client.patch("/tasks/1/status", headers=worker_headers("other"), json={"status": "completed"}).status_code == 200
    client.patch(f"/tasks/{high['id']}/blocker", json={"is_blocked": True, "blocker_reason": "Waiting"})
    summary = client.get("/sprints").json()[0]
    assert summary["task_counts"]["blocked"] == 1 and summary["total_estimated_minutes"] == 630.7
    assert client.get(f"/analytics?sprint_id={sid}").json()["task_counts"]["blocked_active"] == 1
    assert len(client.get(f"/tasks?sprint_id={sid}", headers=worker_headers()).json()) == 2
    end = client.post(url + "/complete").json()
    assert end["completed_count"] == 1 and end["rolled_over_count"] == 3
    assert workload(client) == [0, 69.3]
    backlog = client.get("/tasks?backlog_only=true").json()
    assert len(backlog) == 3
    assert all(t["sprint_id"] is None and not t["is_blocked"] and not t["assigned_employee"] for t in backlog)
    assert client.post(url + "/complete").status_code == 400
    assert client.get("/sprints").json()[0]["id"] == second["id"]


def test_review_gate_and_change_request(workflow):
    client, _, _ = workflow
    path = "/tasks/1/status"

    def patch(status, **extra):
        return client.patch(path, headers=worker_headers(), json={"status": status, **extra})

    for state in ("in_progress", "in_review"):
        denied = patch("completed")
        assert denied.status_code == 400
        assert denied.json()["detail"] == "Tasks must be submitted for review before completion."
        assert patch(state).status_code == 200
    assert patch("completed").status_code == patch("in_progress").status_code == 403
    assert client.get("/analytics").json()["task_counts"]["in_review"] == 1
    assert client.get("/spaces").json()[0]["in_review_count"] == 1
    assert "review" in {i["kind"] for i in client.get("/notifications").json()["items"]}
    note = {"status": "in_progress", "note": "Please add tests"}
    changed = client.patch(path, headers=worker_headers("other"), json=note).json()
    assert changed["comment_count"] == 1
    assert client.get("/tasks/1/comments").json()[0]["body"] == note["note"]
    assert note["note"] in client.get("/tasks/1/activity").text
    assert patch("in_review").status_code == 200
    assert workload(client) == [0, 100]
    client.patch("/tasks/1/blocker", json={"is_blocked": True, "blocker_reason": "Waiting"})
    done = client.patch(path, headers=worker_headers("other"), json={"status": "completed"}).json()
    assert done["actual_minutes"] >= 0.01 and done["completed_at"] and not done["is_blocked"]
    assert client.patch(path, headers=worker_headers("other"), json={"status": "completed"}).json() == done
    assert workload(client) == [0, 69.3]


def test_blockers_comments_activity_and_inbox(workflow):
    from backend.app.models import Task

    client, sessions, _ = workflow
    worker = worker_headers()
    with sessions.begin() as db:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        db.get(Task, 1).created_at = now - timedelta(minutes=90)
        db.get(Task, 1).suggested_deadline_utc = now + timedelta(minutes=10)
        db.get(Task, 2).suggested_deadline_utc = now - timedelta(minutes=1)
    payload = {"is_blocked": True, "blocker_reason": "Waiting for access"}
    assert client.patch("/tasks/1/blocker", headers=worker, json={"is_blocked": True}).status_code == 400
    assert client.patch("/tasks/2/blocker", headers=worker, json=payload).status_code == 403
    assert client.patch("/tasks/1/blocker", headers=worker, json=payload).json()["is_blocked"]
    for suffix in ("comments", "activity"):
        assert client.get("/tasks/2/" + suffix, headers=worker).status_code == 403
    assert client.post("/tasks/2/comments", headers=worker, json={"body": "Hello"}).status_code == 403
    comment = client.post("/tasks/1/comments", headers=worker, json={"body": "Hello"}).json()
    assert comment["author_username"] == "worker" and comment["author_role"] == "employee"
    assert client.get("/tasks/1/comments", headers=worker).json() == [comment]
    items = client.get("/notifications", headers=worker).json()["items"]
    assert {i["kind"] for i in items} == {"assigned", "blocked", "due_soon"}
    assert all(i["task_id"] == 1 for i in items)
    admin = client.get("/notifications").json()
    assert admin["count"] == len(admin["items"])
    assert {"escalated", "blocked", "overdue"} <= {i["kind"] for i in admin["items"]}
    assert client.patch("/tasks/1/blocker", json={"is_blocked": False}).json()["blocker_reason"] is None
    events = client.get("/tasks/1/activity", headers=worker).json()
    assert [e["event_type"] for e in events] == ["TASK_BLOCKED", "TASK_COMMENT_ADDED", "TASK_UNBLOCKED"]


def test_reassign_availability_and_release(workflow):
    client, _, _ = workflow
    path = "/tasks/1/reassign"
    payload = {"employee_id": 1, "reason": "Coverage"}
    assert client.patch(path, json=payload).status_code == 400
    assert client.patch(path, json={**payload, "employee_id": 10}).status_code == 400
    assert client.patch(path, json={**payload, "reason": " "}).status_code == 422
    assert client.patch("/employees/10/availability", json={"is_available": True}).status_code == 400
    assert client.patch("/employees/1/availability", json={"is_available": True}).json()["is_available"]
    assert client.patch(path, json=payload).json()["assigned_employee"]["id"] == 1
    assert workload(client) == [30.7, 69.3]
    assert client.patch("/tasks/1/sprint", json={"sprint_id": None}).json()["status"] == "backlog"
    assert workload(client) == [0, 69.3]
    assert client.patch(path, json=payload).json()["status"] == "assigned"
    submit_for_review(client, 1, "other")
    assert client.patch("/tasks/1/status", headers=worker_headers(), json={"status": "completed"}).status_code == 200
    assert client.patch(path, json=payload).status_code == 400
    events = {e["event_type"] for e in client.get("/audit-logs").json()}
    assert {"TASK_REASSIGNED", "EMPLOYEE_AVAILABILITY_CHANGED"} <= events


@pytest.mark.parametrize("method,path,body", [
    ("post", "/tasks/backlog", {"title": "Basic", "description": "Example"}),
    ("post", "/sprints", {"name": "Sprint"}),
    ("post", "/sprints/1/start", None),
    ("post", "/sprints/1/complete", None),
    ("patch", "/tasks/1/sprint", {"sprint_id": None}),
    ("patch", "/tasks/1/reassign", {"employee_id": 1, "reason": "Coverage"}),
    ("patch", "/employees/1/availability", {"is_available": True}),
])
def test_admin_only_actions(workflow, method, path, body):
    assert workflow[0].request(method, path, json=body, headers=worker_headers()).status_code == 403


def test_reassignment_capacity_is_atomic(workflow):
    from backend.app.models import Employee

    client, sessions, _ = workflow
    with sessions.begin() as db:
        target = db.get(Employee, 1)
        target.is_available = True
        target.current_workload_minutes = 450
    path = "/tasks/1/reassign"
    before = client.get("/tasks").json()
    result = client.patch(path, json={"employee_id": 1, "reason": "Transfer"})
    assert result.status_code == 400
    assert "30.00m free, 30.70m needed" in result.json()["detail"]
    assert client.patch(path, json={"employee_id": 2, "reason": "Same"}).status_code == 200
    assert workload(client) == [450, 100]
    assert client.get("/tasks").json() == before


def test_fractional_reservations(workflow, monkeypatch):
    from backend.app.models import Employee
    from backend.app.routers import tasks

    client, sessions, _ = workflow
    with sessions.begin() as db:
        db.get(Employee, 2).current_workload_minutes = 0
    monkeypatch.setattr(tasks, "estimate_task_duration", lambda *args: SimpleNamespace(
        estimated_minutes=133.45, suggested_deadline_utc=datetime.now(timezone.utc)))
    tickets = [intake(client, path="create-and-assign") for _ in range(3)]
    assert workload(client) == [0, 400.35]
    for ticket in tickets:
        submit_for_review(client, ticket["id"])
        result = client.patch(f"/tasks/{ticket['id']}/status", headers=worker_headers("other"),
                              json={"status": "completed"})
        assert result.status_code == 200
    assert workload(client) == [0, 0]


def test_text_bounds(workflow):
    client, _, _ = workflow
    assert client.post("/tasks/backlog", json={"title": "x"*201, "description": "valid"}).status_code == 422
    assert client.post("/tasks/1/comments", json={"body": "x"*2001}).status_code == 422
    assert client.post("/sprints", json={"name": "QA", "goal": "   "}).json()["goal"] == ""
    assert intake(client, category="   ")["category"] == ""


def test_assignee_only_execution(workflow):
    client, _, _ = workflow
    path = "/tasks/1/status"
    for state, message in [
        ("in_progress", "Only the assigned employee can start work on this task."),
        ("in_review", "Only the assigned employee can submit this task for review."),
    ]:
        before = client.get("/tasks").json()
        for headers in ({}, worker_headers("other")):
            denied = client.patch(path, headers=headers, json={"status": state})
            assert denied.status_code == 403
            assert denied.json()["detail"] == message
            direct = client.patch(path, headers=headers, json={"status": "completed"})
            assert direct.status_code == 400
            assert direct.json()["detail"] == "Tasks must be submitted for review before completion."
        assert client.get("/tasks").json() == before
        assert workload(client) == [0, 100]
        allowed = client.patch(path, headers=worker_headers(), json={"status": state})
        assert allowed.status_code == 200
        assert allowed.json()["status"] == state


@pytest.mark.parametrize("target", ["completed", "in_progress"])
@pytest.mark.parametrize("actor,code", [
    ("other", 200), ("worker", 403), ("admin", 403), ("third", 403), ("missing", 400),
])
def test_peer_review_permissions(peers, actor, code, target):
    from backend.app.models import Task

    client, sessions = peers
    submit_for_review(client, 1)
    with sessions.begin() as db:
        task = db.get(Task, 1)
        assert task.reviewer_id == 1
        task.is_blocked = True
        task.blocker_reason = "Pending feedback"
        if actor == "missing":
            task.reviewer_id = None

    headers = worker_headers("other" if actor == "missing" else actor)
    path = "/tasks/1/status"
    payload = {"status": target, "note": "Add regression coverage"}
    urls = ["/tasks", "/employees", "/tasks/1/comments", "/audit-logs"]
    before = [client.get(url).json() for url in urls]
    result = client.patch(path, headers=headers, json=payload)
    assert result.status_code == code
    data = result.json()
    if code != 200:
        if actor == "missing":
            message = "No peer reviewer is assigned to this task."
        elif target == "in_progress":
            message = "Only the assigned peer reviewer can request changes on this task."
        elif actor == "worker":
            message = "You cannot approve your own task; wait for your assigned peer reviewer."
        else:
            message = "Only the assigned peer reviewer can approve this task."
        assert data["detail"] == message
        assert [client.get(url).json() for url in urls] == before
        return

    assert data["status"] == target and data["reviewer_id"] == 1
    event = client.get("/audit-logs").json()[0]
    assert event["event_type"] == "TASK_STATUS_CHANGED" and event["actor"] == "other"
    if target == "completed":
        assert data["completed_at"] and data["actual_minutes"] >= 0.01
        assert not data["is_blocked"] and data["blocker_reason"] is None
        assert client.patch(path, headers=headers, json=payload).json() == data
        assert workload(client) == [0, 69.3, 0]
    else:
        comment, = client.get("/tasks/1/comments").json()
        assert comment["author_id"] == 1 and comment["body"] == payload["note"]
        assert json.loads(event["details"])["note"] == payload["note"]
        assert workload(client) == [0, 100, 0]
        again = client.patch(path, headers=worker_headers(), json={"status": "in_review"})
        assert again.json()["reviewer_id"] == 1
