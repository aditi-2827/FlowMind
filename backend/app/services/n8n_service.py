"""Dispatch plain event snapshots after commit. Never pass ORM sessions to workers."""
import errno
import json
import logging
import math
import os
import socket
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import timezone
from http.client import IncompleteRead
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..database import engine
from ..models import WebhookDelivery, utc_now

logger = logging.getLogger(__name__)


def _employee(person):
    if person is None:
        return None
    return {"id": person.id, "username": person.username, "full_name": person.full_name,
            "skill_tier": person.skill_tier}


def build_task_webhook_payload(task, actor, event, note=None):
    space, sprint = task.space, task.sprint
    deadline = task.suggested_deadline_utc
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=timezone.utc)
    return {
        "event": event,
        "event_id": str(uuid4()),
        "occurred_at_utc": utc_now().isoformat(),
        "task_id": task.id,
        "title": task.title,
        "category": task.category,
        "predicted_tier": task.predicted_tier,
        "classification_confidence": task.classification_confidence,
        "estimated_minutes": task.estimated_minutes,
        "suggested_deadline_utc": deadline.astimezone(timezone.utc).isoformat(),
        "status": task.status,
        "assignment_reason": task.assignment_reason,
        "assigned_employee": _employee(task.assigned_employee),
        "reviewer": _employee(task.reviewer),
        "actor": {"username": actor.username, "full_name": actor.full_name} if actor else None,
        "work_type": task.work_type,
        "space": {"id": space.id, "key": space.key, "name": space.name} if space else None,
        "sprint": {"id": sprint.id, "name": sprint.name} if sprint else None,
        "blocker_reason": task.blocker_reason,
        "note": note,
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # Never forward the shared secret or task data to a redirect destination.
    def redirect_request(self, *args, **kwargs):
        return None


def _post(request, timeout):
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code


def _timeout():
    try:
        seconds = float(os.getenv("N8N_WEBHOOK_TIMEOUT_SECONDS", "3.0"))
    except ValueError:
        return 3.0
    return min(seconds, 10.0) if math.isfinite(seconds) and seconds > 0 else 3.0


def _transient(error):
    if isinstance(error, socket.gaierror):
        return error.errno == socket.EAI_AGAIN
    return isinstance(error, (TimeoutError, ConnectionError, IncompleteRead)) or (
        isinstance(error, OSError) and error.errno in {
            errno.EAGAIN, errno.EHOSTUNREACH, errno.ENETUNREACH, errno.ENETDOWN, errno.ETIMEDOUT,
        }
    )


def _send(payload):
    start = time.monotonic()
    row = WebhookDelivery(event_id=payload["event_id"], task_id=payload["task_id"],
                          event_type=payload["event"], target_url="", status="failed", attempts=1)
    try:
        url = os.getenv("N8N_WEBHOOK_URL", "").strip()
        if not url:
            row.status = "skipped"
            row.error_message = "Webhook URL is not configured"
            return row
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
            raise ValueError("Invalid webhook URL")
        row.target_url = parts._replace(query="", fragment="").geturl()[:512]
        headers = {"Content-Type": "application/json", "X-FlowMind-Event": row.event_type,
                   "X-FlowMind-Delivery": row.event_id}
        secret = os.getenv("N8N_WEBHOOK_SECRET", "").strip()
        if secret:
            headers["X-FlowMind-Secret"] = secret
        request = urllib.request.Request(url, method="POST", headers=headers,
                                         data=json.dumps(payload, allow_nan=False).encode("utf-8"))
        timeout = _timeout()
        for attempt in (1, 2):
            row.attempts = attempt
            row.http_status = None
            try:
                code = _post(request, timeout)
                row.http_status = code
                if 200 <= code < 300:
                    row.status = "delivered"
                    row.error_message = None
                    break
                row.error_message = f"HTTP {code}"
                if not 500 <= code < 600:
                    break
            except (OSError, IncompleteRead) as exc:
                reason = getattr(exc, "reason", exc)
                row.error_message = type(reason).__name__
                if not _transient(reason):
                    break
            if attempt == 1:
                time.sleep(0.25)
    except Exception as exc:
        # Exception text and server response bodies may contain credentials or task data.
        row.error_message = type(exc).__name__
    finally:
        row.latency_ms = round((time.monotonic() - start) * 1000)
    return row


def dispatch_after_commit(db, payloads):
    """Keep network waits outside DB transactions and persist outcomes in input order."""
    if not payloads:
        return []
    try:
        if len(payloads) == 1:
            rows = [_send(payloads[0])]
        else:
            with ThreadPoolExecutor(max_workers=4) as pool:
                rows = list(pool.map(_send, payloads))
        bind = db.get_bind() if db is not None else engine
        with Session(bind, expire_on_commit=False) as deliveries, deliveries.begin():
            deliveries.add_all(rows)
        return rows
    except Exception as exc:
        logger.error("Webhook dispatch or persistence failed (%s)", type(exc).__name__)
        return []


def trigger_task_webhook(payload, *, db=None) -> bool:
    """Single-event compatibility interface for callers that expect a boolean."""
    rows = dispatch_after_commit(db, [payload])
    return bool(rows and rows[0].status == "delivered")


def with_delivery_status(db, tasks):
    """Read one latest row per task and whether any attempt ever succeeded."""
    if not tasks:
        return tasks
    d = WebhookDelivery
    ranked = select(
        d.task_id, d.event_type, d.status,
        func.row_number().over(partition_by=d.task_id, order_by=(d.created_at.desc(), d.id.desc())).label("rn"),
        func.max(case((d.status == "delivered", 1), else_=0)).over(partition_by=d.task_id).label("sent"),
    ).where(d.task_id.in_([t.id for t in tasks])).subquery()
    try:
        rows = db.execute(select(ranked).where(ranked.c.rn == 1))
        latest = {row.task_id: row for row in rows}
        for task in tasks:
            row = latest.get(task.id)
            if row:
                task.n8n_triggered = bool(row.sent)
                task.n8n_last_event = row.event_type
                task.n8n_last_status = row.status
    except Exception as exc:
        logger.error("Could not read webhook history (%s)", type(exc).__name__)
    return tasks
