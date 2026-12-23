"""Send task events to n8n without interrupting task assignment."""

import json
import logging
import math
import os
import urllib.error
import urllib.request
from datetime import timezone
from http.client import HTTPException

logger = logging.getLogger(__name__)


def trigger_task_webhook(payload: dict) -> bool:
    """Return True only when n8n responds with a 2xx status."""
    url = os.getenv("N8N_WEBHOOK_URL", "").strip()
    if not url:
        logger.info("N8N_WEBHOOK_URL is unset or empty. Skipping webhook.")
        return False

    try:
        timeout = float(os.getenv("N8N_WEBHOOK_TIMEOUT_SECONDS", "3.0"))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Webhook timeout must be finite and positive")
        request = urllib.request.Request(
            url,
            data=json.dumps(payload, allow_nan=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        if request.type not in {"http", "https"}:
            raise ValueError("Expected an HTTP or HTTPS webhook URL")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if 200 <= response.status < 300:
                return True
            logger.warning("n8n webhook returned HTTP %s", response.status)
    except urllib.error.HTTPError as error:
        error.close()
        logger.warning("n8n webhook returned HTTP %s", error.code)
    except (urllib.error.URLError, TimeoutError, OSError, HTTPException,
            ValueError, TypeError, OverflowError) as error:
        logger.warning("n8n webhook failed (%s)", type(error).__name__)
    return False


def build_task_webhook_payload(task, assigned_employee=None) -> dict:
    """Build an assignment or escalation event with a UTC deadline."""
    deadline = task.suggested_deadline_utc
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=timezone.utc)

    employee = None
    if assigned_employee is not None:
        employee = {
            "id": assigned_employee.id,
            "username": assigned_employee.username,
            "full_name": assigned_employee.full_name,
            "skill_tier": assigned_employee.skill_tier,
        }

    return {
        "event": "TASK_ASSIGNED" if employee is not None else "TASK_ESCALATED",
        "task_id": task.id,
        "title": task.title,
        "category": task.category,
        "predicted_tier": task.predicted_tier,
        "classification_confidence": task.classification_confidence,
        "estimated_minutes": task.estimated_minutes,
        "suggested_deadline_utc": deadline.astimezone(timezone.utc).isoformat(),
        "status": task.status,
        "assignment_reason": task.assignment_reason,
        "assigned_employee": employee,
    }
