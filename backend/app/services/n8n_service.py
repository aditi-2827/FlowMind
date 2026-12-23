"""Build task events for n8n."""

from datetime import timezone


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
