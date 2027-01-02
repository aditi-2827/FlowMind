"""Automation contracts, isolated routing and transport failures. Never contact live n8n."""
import json
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Barrier, Thread
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import URLError
from uuid import UUID

import pytest
from sqlalchemy import event

from backend.tests.test_portal import portal, submit_for_review, worker_headers
from backend.tests.test_workflow import intake


@pytest.fixture
def automation(portal, monkeypatch):
    from backend.app.models import Space
    from backend.app.routers import tasks
    from backend.app.services import n8n_service as service

    client, sessions, _ = portal
    with sessions.begin() as db:
        db.add(Space(id=1, key="ENG", name="Engineering", default_categories="api"))
    monkeypatch.setenv("N8N_WEBHOOK_URL", "https://hooks.invalid/events?token=private#fragment")
    monkeypatch.setenv("N8N_WEBHOOK_TIMEOUT_SECONDS", "3.0")
    monkeypatch.setattr(tasks, "classify_task", Mock(return_value=SimpleNamespace(
        predicted_tier="Basic", confidence=0.9)))
    monkeypatch.setattr(tasks, "estimate_task_duration", Mock(return_value=SimpleNamespace(
        estimated_minutes=40.25, suggested_deadline_utc=datetime(2030, 1, 1, tzinfo=timezone.utc))))
    post = Mock(return_value=200)
    monkeypatch.setattr(service, "_post", post)
    return client, sessions, post


def create(client):
    return intake(client, path="create-and-assign")


def history(client, **params):
    response = client.get("/automations/deliveries", params=params)
    assert response.status_code == 200
    return response.json()


def test_six_event_contract_and_transition_guards(automation):
    client, _, post = automation
    sid = client.post("/sprints", json={"name": "Cycle"}).json()["id"]
    task = intake(client, path="create-and-assign", sprint_id=sid)
    assert task["assigned_employee"]["username"] == "worker"
    submit_for_review(client, task["id"])
    path = f"/tasks/{task['id']}"
    change = client.patch(path + "/status", headers=worker_headers("other"),
                          json={"status": "in_progress", "note": "Check latency"})
    assert change.status_code == 200
    for blocked in (True, True, False):
        result = client.patch(path + "/blocker", headers=worker_headers(),
                              json={"is_blocked": blocked, "blocker_reason": "Need access"})
        assert result.status_code == 200
    for owner in (1, 2):
        assert client.patch(f"/employees/{owner}/availability", json={"is_available": False}).is_success
    escalated = create(client)
    assert escalated["status"] == "unassigned"
    assert client.patch("/employees/2/availability", json={"is_available": True}).is_success
    claim = client.post(f"/tasks/{escalated['id']}/claim", headers=worker_headers())
    assert claim.status_code == 200 and claim.json()["n8n_last_event"] == "TASK_CLAIMED"

    bodies = [json.loads(c.args[0].data) for c in post.call_args_list]
    assert [b["event"] for b in bodies] == [
        "TASK_ASSIGNED", "PEER_REVIEW_REQUESTED", "TASK_CHANGES_REQUESTED",
        "TASK_BLOCKED", "TASK_ESCALATED", "TASK_CLAIMED",
    ]
    assert len({b["event_id"] for b in bodies}) == 6
    for body in bodies:
        assert set(body) == {
            "event", "task_id", "title", "category", "predicted_tier", "classification_confidence",
            "estimated_minutes", "suggested_deadline_utc", "status", "assignment_reason",
            "assigned_employee", "event_id", "occurred_at_utc", "work_type", "space", "sprint",
            "reviewer", "actor", "blocker_reason", "note",
        }
        assert UUID(body["event_id"]).version == 4
        for field in ("occurred_at_utc", "suggested_deadline_utc"):
            assert datetime.fromisoformat(body[field]).utcoffset() == timedelta(0)
        assert body["space"] == {"id": 1, "key": "ENG", "name": "Engineering"}
        assert body["work_type"] == "bug"
        assert set(body["actor"]) == {"username", "full_name"}
    assigned, review, changes, blocked, escalation, claimed = bodies
    assert assigned["sprint"] == {"id": sid, "name": "Cycle"}
    assert assigned["actor"]["username"] == "admin"
    assert review["reviewer"] == {"id": 1, "username": "other", "full_name": "Other User",
                                  "skill_tier": "intermediate"}
    assert changes["note"] == "Check latency" and changes["actor"]["username"] == "other"
    assert blocked["blocker_reason"] == "Need access"
    assert escalation["assigned_employee"] is escalation["sprint"] is None
    assert claimed["reviewer"] is None and claimed["assigned_employee"]["id"] == 2
    assert [d["event_id"] for d in history(client)] == [b["event_id"] for b in reversed(bodies)]


def test_headers_redaction_and_persistent_history(automation, monkeypatch):
    client, _, post = automation
    monkeypatch.setenv("N8N_WEBHOOK_SECRET", "test-only")
    task = create(client)
    request, timeout = post.call_args.args
    assert request.get_method() == "POST" and timeout == 3.0
    headers = {k.lower(): v for k, v in request.header_items()}
    delivery, = history(client)
    assert headers["x-flowmind-secret"] == "test-only"
    assert headers["x-flowmind-event"] == delivery["event_type"] == "TASK_ASSIGNED"
    assert headers["x-flowmind-delivery"] == delivery["event_id"] == json.loads(request.data)["event_id"]
    assert delivery["target_url"] == "https://hooks.invalid/events"
    assert delivery["attempts"] == 1 and delivery["latency_ms"] >= 0
    assert delivery["http_status"] == 200 and delivery["error_message"] is None
    assert task["n8n_triggered"] and task["n8n_last_status"] == "delivered"
    post.return_value = 400
    client.patch(f"/tasks/{task['id']}/blocker", json={"is_blocked": True, "blocker_reason": "Waiting"})
    saved = next(t for t in client.get("/tasks").json() if t["id"] == task["id"])
    assert saved["n8n_triggered"] is True
    assert (saved["n8n_last_event"], saved["n8n_last_status"]) == ("TASK_BLOCKED", "failed")


@pytest.mark.parametrize("outcomes,expected,status", [
    ([503, 200], "delivered", 200),
    ([500, 503], "failed", 503),
    ([400], "failed", 400),
    ([429], "failed", 429),
    ([URLError(ConnectionRefusedError()), 200], "delivered", 200),
    ([TimeoutError("private"), TimeoutError("private")], "failed", None),
])
def test_attempts_and_task_commit(automation, monkeypatch, outcomes, expected, status):
    from backend.app.services import n8n_service as service
    from backend.app.models import Task

    client, sessions, post = automation
    delay = Mock()
    monkeypatch.setattr(service, "time", SimpleNamespace(sleep=delay, monotonic=service.time.monotonic))
    committed = []

    def respond(request, timeout):
        with sessions() as db:
            committed.append(db.get(Task, json.loads(request.data)["task_id"]).status)
        value = outcomes[len(committed) - 1]
        if isinstance(value, Exception):
            raise value
        return value

    post.side_effect = respond
    task = create(client)
    row, = history(client)
    assert committed == ["assigned"] * len(outcomes)
    assert row["attempts"] == post.call_count == len(outcomes)
    assert (row["status"], row["http_status"]) == (expected, status)
    assert task["n8n_triggered"] == (expected == "delivered")
    assert "private" not in json.dumps(row)
    assert len({c.args[0].data for c in post.call_args_list}) == 1
    assert not any(k.lower() == "x-flowmind-secret" for k, _ in post.call_args.args[0].header_items())
    if len(outcomes) == 2:
        delay.assert_called_once_with(0.25)
    else:
        delay.assert_not_called()


def test_skipped_and_delivery_access(automation, monkeypatch):
    client, _, post = automation
    assert client.get("/automations/deliveries", headers={"Authorization": ""}).status_code == 401
    assert client.get("/automations/deliveries", headers=worker_headers()).status_code == 403
    assert client.get("/automations/deliveries?limit=201").status_code == 422
    assert client.get("/automations/deliveries?status=other").status_code == 422
    create(client)
    monkeypatch.delenv("N8N_WEBHOOK_URL")
    task = create(client)
    assert task["n8n_last_status"] == "skipped" and not task["n8n_triggered"]
    assert post.call_count == 1
    latest, = history(client, limit=1)
    assert latest["attempts"] == 1 and latest["http_status"] is None and latest["target_url"] == ""
    assert history(client, task_id=task["id"], status="skipped", event_type="TASK_ASSIGNED") == [latest]
    assert history(client, task_id=task["id"], status="delivered") == []
    assert history(client, event_type="TASK_CLAIMED") == []


def test_sprint_parallel_dispatch_and_batch_lookup(automation):
    client, sessions, post = automation
    sid = client.post("/sprints", json={"name": "Parallel"}).json()["id"]
    ids = [intake(client, sprint_id=sid)["id"] for _ in range(4)]
    barrier = Barrier(4, timeout=5)

    def complete(request, timeout):
        barrier.wait()
        return 400 if json.loads(request.data)["task_id"] == ids[1] else 200

    post.side_effect = complete
    results = client.post(f"/sprints/{sid}/start").json()["tasks"]
    assert [t["id"] for t in results] == ids
    assert [t["n8n_triggered"] for t in results] == [True, False, True, True]
    with sessions() as db:
        engine = db.get_bind()
    queries = []

    @event.listens_for(engine, "before_cursor_execute")
    def record(conn, cursor, statement, parameters, context, executemany):
        if "webhook_deliveries" in statement:
            queries.append(statement)

    try:
        assert len(client.get("/tasks").json()) == 7
        assert len(queries) == 1
    finally:
        event.remove(engine, "before_cursor_execute", record)


def test_delivery_storage_failure_does_not_undo_assignment(automation, monkeypatch):
    from backend.app.services import n8n_service as service

    client, _, _ = automation
    monkeypatch.setattr(service, "Session", Mock(side_effect=RuntimeError("storage unavailable")))
    task = create(client)
    assert task["status"] == "assigned"
    assert task["id"] in {t["id"] for t in client.get("/tasks").json()}
    assert history(client) == []


def test_loopback_http_retry_and_redirect_guard(portal, monkeypatch):
    client, _, _ = portal
    requests = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append((self.headers, self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response([503, 200, 302][len(requests) - 1])
            if len(requests) == 3:
                self.send_header("Location", "/unexpected")
            self.end_headers()

        def do_GET(self):
            requests.append(("unexpected redirect", None))
            self.send_error(400)

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Receiver) as server:
        monkeypatch.setenv("NO_PROXY", "127.0.0.1")
        monkeypatch.setenv("N8N_WEBHOOK_URL", f"http://127.0.0.1:{server.server_port}/hook")
        monkeypatch.setenv("N8N_WEBHOOK_SECRET", "loopback-only")
        monkeypatch.setenv("N8N_WEBHOOK_TIMEOUT_SECONDS", "2")
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for task_id in (1, 2):
                response = client.patch(f"/tasks/{task_id}/blocker",
                                        json={"is_blocked": True, "blocker_reason": "Waiting"})
                assert response.status_code == 200
        finally:
            server.shutdown()
            thread.join()
    assert len(requests) == 3
    redirected, delivered = history(client)
    assert (redirected["status"], redirected["http_status"], redirected["attempts"]) == ("failed", 302, 1)
    assert (delivered["status"], delivered["http_status"], delivered["attempts"]) == ("delivered", 200, 2)
    assert requests[0][1] == requests[1][1]
    for headers, body in requests[:2]:
        assert headers["X-FlowMind-Event"] == "TASK_BLOCKED"
        assert headers["X-FlowMind-Secret"] == "loopback-only"
        assert headers["X-FlowMind-Delivery"] == delivered["event_id"] == json.loads(body)["event_id"]
