import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, joinedload

from ..auth import get_current_employee, require_admin
from ..database import get_db
from ..models import AuditLog, Employee, Task
from ..schemas import (
    TaskClassifyRequest, TaskClassifyResponse, TaskCreateAssignRequest,
    TaskCreateAssignResponse, TaskDurationRequest, TaskDurationResponse, TaskOut, TaskStatusUpdate,
)
from ..services.assignment_service import select_best_employee
from ..services.n8n_service import build_task_webhook_payload, trigger_task_webhook
from ..services.ml_service import (
    ClassifierUnavailable, DurationUnavailable, classify_task, estimate_task_duration,
)


router = APIRouter(prefix="/tasks", tags=["Tasks"])


@router.post("/classify", response_model=TaskClassifyResponse)
def classify(
    payload: TaskClassifyRequest,
    employee: Employee = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> TaskClassifyResponse:
    """Predict the task tier and record the authenticated employee's classification."""
    try:
        result = classify_task(payload.title, payload.description, payload.category)
    except ClassifierUnavailable as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error

    details = {
        "employee_id": employee.id,
        "title": payload.title,
        "predicted_tier": result.predicted_tier,
        "confidence": result.confidence,
    }
    db.add(AuditLog(event_type="TASK_CLASSIFIED", actor=employee.username, details=json.dumps(details)))
    db.commit()
    return result


@router.post("/estimate-duration", response_model=TaskDurationResponse)
def estimate_duration(
    payload: TaskDurationRequest,
    employee: Employee = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> TaskDurationResponse:
    """Suggest a UTC deadline based on effort alone, without scheduling the task."""
    try:
        result = estimate_task_duration(payload.title, payload.description)
    except DurationUnavailable as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error

    details = {
        "employee_id": employee.id,
        "title": payload.title,
        **result.model_dump(mode="json", include={"estimated_minutes", "suggested_deadline_utc"}),
    }
    db.add(AuditLog(event_type="TASK_DURATION_ESTIMATED", actor=employee.username,
                    details=json.dumps(details)))
    db.commit()
    return result


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _task_out(task: Task) -> TaskOut:
    """Restore UTC offsets omitted by the timezone-naive database columns."""
    result = TaskOut.model_validate(task)
    result.suggested_deadline_utc = as_utc(result.suggested_deadline_utc)
    result.created_at = as_utc(result.created_at)
    if result.started_at is not None:
        result.started_at = as_utc(result.started_at)
    if result.completed_at is not None:
        result.completed_at = as_utc(result.completed_at)
    return result


@router.post("/create-and-assign", response_model=TaskCreateAssignResponse, status_code=201)
def create_and_assign(
    payload: TaskCreateAssignRequest,
    current_employee: Employee = Depends(require_admin),
    db: Session = Depends(get_db),
) -> TaskCreateAssignResponse:
    """Persist the task, workload change and audit event before notifying n8n."""
    try:
        classification = classify_task(payload.title, payload.description, payload.category)
        estimate = estimate_task_duration(payload.title, payload.description)
    except (ClassifierUnavailable, DurationUnavailable) as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error

    deadline = estimate.suggested_deadline_utc
    if isinstance(deadline, str):
        deadline = datetime.fromisoformat(deadline)
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=timezone.utc)

    # Lock in a consistent order and refresh any employee cached during JWT lookup.
    employees = (
        db.query(Employee).filter(Employee.role != "admin")
        .order_by(Employee.id).populate_existing().with_for_update().all()
    )
    winner, reason = select_best_employee(
        employees, classification.predicted_tier, estimate.estimated_minutes, payload.category
    )
    task = Task(
        title=payload.title,
        description=payload.description,
        category=payload.category,
        predicted_tier=classification.predicted_tier,
        classification_confidence=classification.confidence,
        estimated_minutes=estimate.estimated_minutes,
        suggested_deadline_utc=deadline.astimezone(timezone.utc).replace(tzinfo=None),
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        status="assigned" if winner else "unassigned",
        assigned_employee_id=winner.id if winner else None,
        assignment_reason=reason,
    )
    if winner:
        winner.current_workload_minutes += int(round(estimate.estimated_minutes))
    db.add(task)
    db.flush()
    details = {
        "task_id": task.id,
        "title": task.title,
        "predicted_tier": task.predicted_tier,
        "estimated_minutes": task.estimated_minutes,
        "assigned_employee_id": task.assigned_employee_id,
        "assignment_reason": reason,
    }
    db.add(AuditLog(
        event_type="TASK_ASSIGNED" if winner else "TASK_ESCALATED",
        actor=current_employee.username,
        details=json.dumps(details),
    ))
    db.commit()
    db.refresh(task)

    webhook_payload = build_task_webhook_payload(task, winner)
    n8n_triggered = trigger_task_webhook(webhook_payload)
    return TaskCreateAssignResponse(**_task_out(task).model_dump(), n8n_triggered=n8n_triggered)


@router.get("", response_model=list[TaskOut])
def list_tasks(
    current_employee: Employee = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> list[TaskOut]:
    """List tasks visible to the signed-in account, newest first."""
    query = db.query(Task).options(joinedload(Task.assigned_employee))
    if current_employee.role != "admin":
        query = query.filter(Task.assigned_employee_id == current_employee.id)
    tasks = query.order_by(Task.created_at.desc()).all()
    return [_task_out(task) for task in tasks]


STATUS_TRANSITIONS = {
    "assigned": {"in_progress", "completed"},
    "in_progress": {"completed"},
    "completed": set(),
}


@router.patch("/{task_id}/status", response_model=TaskOut)
def update_task_status(
    task_id: int,
    payload: TaskStatusUpdate,
    current_employee: Employee = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> TaskOut:
    """Serialize status changes so concurrent completions release workload once."""
    task = db.query(Task).filter(Task.id == task_id).with_for_update().one_or_none()
    if task is None:
        raise HTTPException(404, "Task not found")
    if current_employee.role != "admin" and task.assigned_employee_id != current_employee.id:
        raise HTTPException(403, "Task is not assigned to you")

    previous = task.status
    requested = payload.status
    if requested not in STATUS_TRANSITIONS:
        raise HTTPException(400, "Status must be assigned, in_progress or completed")
    if previous == requested:
        return _task_out(task)
    if requested not in STATUS_TRANSITIONS.get(previous, set()) or task.assigned_employee_id is None:
        raise HTTPException(400, f"Cannot change task status from {previous} to {requested}")

    now = datetime.now(timezone.utc)
    if requested == "in_progress" and task.started_at is None:
        task.started_at = now.replace(tzinfo=None)
    if requested == "completed":
        task.completed_at = now.replace(tzinfo=None)
        base_time = as_utc(task.started_at or task.created_at)
        task.actual_minutes = round(max((now - base_time).total_seconds() / 60.0, 0.01), 2)
        # Refresh the workload even when JWT authentication already loaded this employee.
        employee = (
            db.query(Employee)
            .filter(Employee.id == task.assigned_employee_id)
            .populate_existing()
            .with_for_update()
            .one()
        )
        employee.current_workload_minutes = max(
            0, employee.current_workload_minutes - round(task.estimated_minutes)
        )

    task.status = requested
    db.add(AuditLog(
        event_type="TASK_STATUS_CHANGED",
        actor=current_employee.username,
        details=json.dumps({
            "task_id": task.id,
            "assigned_employee_id": task.assigned_employee_id,
            "old_status": previous,
            "new_status": requested,
        }),
    ))
    db.flush()
    result = _task_out(task)
    db.commit()
    return result
