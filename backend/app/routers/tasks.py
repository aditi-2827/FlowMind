import json
from datetime import datetime, timezone

from ..precision import round_half_up
from fastapi import Query, APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, joinedload

from ..auth import get_current_employee, require_admin
from ..database import get_db
from ..models import AuditLog, Employee, Task, Space, Sprint, TaskComment, utc_now
from ..schemas import (
    AvailableTask, BacklogOut, TaskClassifyRequest, TaskClassifyResponse, TaskCreateAssignRequest,
    TaskCreateAssignResponse, TaskDurationRequest, TaskDurationResponse, TaskOut, TaskStatusUpdate,
)
from ..services.assignment_service import (
    TASK_RANK, matches_domain, review_domains, select_best_employee, select_peer_reviewer, task_domains,
)
from ..services.n8n_service import build_task_webhook_payload, trigger_task_webhook, with_delivery_status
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
    """Normalize UTC offsets, including naive SQLite test values."""
    result = TaskOut.model_validate(task)
    result.suggested_deadline_utc = as_utc(result.suggested_deadline_utc)
    result.created_at = as_utc(result.created_at)
    if result.started_at is not None:
        result.started_at = as_utc(result.started_at)
    if result.completed_at is not None:
        result.completed_at = as_utc(result.completed_at)
    return result


def audit(db, actor, event, **details):
    db.add(AuditLog(event_type=event, actor=actor.username, details=json.dumps(details)))


def get_task(db, task_id, lock=False):
    query = db.query(Task).filter(Task.id == task_id)
    task = (query.with_for_update() if lock else query).one_or_none()
    if not task:
        raise HTTPException(404, "Task not found")
    return task


def visible_tasks(db, actor):
    query = db.query(Task)
    if actor.role != "admin":
        query = query.filter((Task.assigned_employee_id == actor.id) | (Task.reviewer_id == actor.id))
    return query


def task_access(db, task_id, actor, lock=False, *, collaboration=False):
    task = get_task(db, task_id, lock)
    if collaboration and task.reviewer_id == actor.id:
        return task
    if actor.role != "admin" and task.assigned_employee_id != actor.id:
        raise HTTPException(403, "Task is not assigned to you")
    return task


def locked_staff(db):
    return (db.query(Employee).filter(Employee.role != "admin")
            .order_by(Employee.id).populate_existing().with_for_update().all())


def release(task, employee):
    employee.current_workload_minutes = max(round_half_up(0), employee.current_workload_minutes - round_half_up(task.estimated_minutes))


def finish_task(db, task, webhook=None):
    db.flush()
    result = _task_out(task)
    db.commit()
    if webhook:
        trigger_task_webhook(webhook, db=db)
    return with_delivery_status(db, [result])[0]


def route_task(db, actor, task, staff):
    winner, reason = select_best_employee(staff, task.predicted_tier, task.estimated_minutes, task.category)
    task.assigned_employee = winner
    task.status = "assigned" if winner else "unassigned"
    task.assignment_reason = reason
    if winner:
        winner.current_workload_minutes += round_half_up(task.estimated_minutes)
    event = "TASK_ASSIGNED" if winner else "TASK_ESCALATED"
    audit(db, actor, event,
          task_id=task.id, title=task.title, predicted_tier=task.predicted_tier,
          estimated_minutes=task.estimated_minutes, assigned_employee_id=winner.id if winner else None,
          assignment_reason=reason)
    return build_task_webhook_payload(task, actor, event)


def sprint_for_write(db, sprint_id):
    sprint = db.query(Sprint).filter(Sprint.id == sprint_id).with_for_update().one_or_none()
    if not sprint:
        raise HTTPException(404, "Sprint not found")
    if sprint.status == "completed":
        raise HTTPException(400, "Sprint already completed")
    return sprint


def check_space(db, space_id):
    if space_id is not None and db.get(Space, space_id) is None:
        raise HTTPException(404, "Space not found")


def intake(db, payload, fast_track):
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

    space_id = payload.space_id
    check_space(db, space_id)
    if space_id is None and payload.category:
        for space in db.query(Space).order_by(Space.id):
            if payload.category.lower() in space.default_categories.split(","):
                space_id = space.id
                break
    sprint = None
    if payload.sprint_id is not None:
        sprint = sprint_for_write(db, payload.sprint_id)
    elif fast_track and "sprint_id" not in payload.model_fields_set:
        sprint = db.query(Sprint).filter(Sprint.status == "active").with_for_update().one_or_none()
    if sprint and sprint.space_id is not None:
        if space_id is not None and space_id != sprint.space_id:
            raise HTTPException(400, "Task and sprint spaces differ")
        space_id = sprint.space_id
    task = Task(
        title=payload.title, description=payload.description, category=payload.category,
        work_type=payload.work_type, space_id=space_id, sprint_id=sprint.id if sprint else None,
        predicted_tier=classification.predicted_tier, classification_confidence=classification.confidence,
        estimated_minutes=estimate.estimated_minutes, suggested_deadline_utc=as_utc(deadline),
        created_at=utc_now(), status="backlog", assignment_reason="Awaiting assignment",
    )
    db.add(task)
    db.flush()
    return task


@router.post("/backlog", response_model=BacklogOut, status_code=201)
def backlog(payload: TaskCreateAssignRequest, actor: Employee = Depends(require_admin),
            db: Session = Depends(get_db)):
    task = intake(db, payload, False)
    audit(db, actor, "TASK_CREATED_BACKLOG", task_id=task.id, title=task.title,
          space_id=task.space_id, sprint_id=task.sprint_id)
    result = BacklogOut(**_task_out(task).model_dump(), confidence_score=task.classification_confidence)
    db.commit()
    return result


@router.post("/create-and-assign", response_model=TaskCreateAssignResponse, status_code=201)
def create_and_assign(
    payload: TaskCreateAssignRequest,
    current_employee: Employee = Depends(require_admin),
    db: Session = Depends(get_db),
) -> TaskCreateAssignResponse:
    """Persist the task, workload change and audit event before notifying n8n."""
    task = intake(db, payload, True)
    webhook = route_task(db, current_employee, task, locked_staff(db))
    return finish_task(db, task, webhook)


@router.get("", response_model=list[TaskOut])
def list_tasks(
    space_id: int | None = Query(None, ge=1), sprint_id: int | None = Query(None, ge=1), backlog_only: bool = False,
    current_employee: Employee = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> list[TaskOut]:
    """List tasks visible to the signed-in account, newest first."""
    query = visible_tasks(db, current_employee).options(joinedload(Task.assigned_employee), joinedload(Task.reviewer))
    if space_id is not None:
        query = query.filter(Task.space_id == space_id)
    if sprint_id is not None:
        query = query.filter(Task.sprint_id == sprint_id)
    if backlog_only:
        query = query.filter(Task.status == "backlog")
    tasks = query.order_by(Task.created_at.desc()).all()
    return with_delivery_status(db, [_task_out(task) for task in tasks])


@router.get("/available", response_model=list[AvailableTask])
def available_tasks(
    employee: Employee = Depends(get_current_employee),
    db: Session = Depends(get_db),
):
    if employee.role == "admin":
        raise HTTPException(403, "Open queue claiming is for employees only.")
    remaining = employee.daily_capacity_minutes - employee.current_workload_minutes
    rows = (db.query(Task, Space.default_categories)
            .outerjoin(Space, Space.id == Task.space_id)
            .options(joinedload(Task.reviewer))
            .filter(Task.status == "unassigned", Task.assigned_employee_id.is_(None)))
    queue = [
        AvailableTask(
            **_task_out(task).model_dump(),
            domain_match=matches_domain(employee, task_domains(task.category, categories)),
            has_capacity=round_half_up(task.estimated_minutes) <= remaining,
        )
        for task, categories in rows
    ]
    return sorted(with_delivery_status(db, queue), key=lambda t: (
        not t.domain_match, -TASK_RANK.get(t.predicted_tier.casefold(), -1), t.created_at, t.id,
    ))


@router.post("/{task_id}/claim", response_model=TaskOut)
def claim_task(
    task_id: int,
    employee: Employee = Depends(get_current_employee),
    db: Session = Depends(get_db),
):
    if employee.role == "admin":
        raise HTTPException(403, "Administrator accounts cannot claim tasks.")
    task = get_task(db, task_id, lock=True)
    if task.status != "unassigned" or task.assigned_employee_id is not None:
        raise HTTPException(409, "This task is no longer available to claim.")

    # Lock task before employee, refreshing the profile loaded during authentication.
    db.refresh(employee, with_for_update=True)
    if employee.role == "admin":
        raise HTTPException(403, "Administrator accounts cannot claim tasks.")
    if not employee.is_available:
        raise HTTPException(400, "Resume availability before claiming a new task.")
    needed = round_half_up(task.estimated_minutes)
    remaining = employee.daily_capacity_minutes - employee.current_workload_minutes
    if needed > remaining:
        raise HTTPException(400, "Not enough remaining capacity to claim this task "
                            f"({remaining:.2f}m free, {needed:.2f}m needed).")

    task.reviewer = None
    task.assigned_employee = employee
    task.status = "assigned"
    task.assignment_reason = f"Voluntarily claimed by {employee.full_name} ({employee.skill_tier})."
    employee.current_workload_minutes += needed
    audit(db, employee, "TASK_CLAIMED", task_id=task.id, title=task.title,
          assigned_employee_id=employee.id, estimated_minutes=float(needed),
          daily_capacity_minutes=employee.daily_capacity_minutes,
          remaining_before=float(remaining), remaining_after=float(remaining - needed))
    return finish_task(db, task, build_task_webhook_payload(task, employee, "TASK_CLAIMED"))


STATUS_TRANSITIONS = {
    "assigned": {"in_progress"},
    "in_progress": {"in_review"},
    "in_review": {"in_progress", "completed"},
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
    task = get_task(db, task_id, lock=True)
    previous = task.status
    requested = payload.status
    admin = current_employee.role == "admin"
    owner = current_employee.id == task.assigned_employee_id
    if previous in ("assigned", "in_progress") and requested == "completed":
        raise HTTPException(400, "Tasks must be submitted for review before completion.")
    if admin or not owner:
        if previous == "assigned" and requested == "in_progress":
            raise HTTPException(403, "Only the assigned employee can start work on this task.")
        if previous == "in_progress" and requested == "in_review":
            raise HTTPException(403, "Only the assigned employee can submit this task for review.")
    is_reviewer = not admin and current_employee.id == task.reviewer_id
    if previous == "in_review" and requested in ("completed", "in_progress"):
        if task.reviewer_id is None:
            raise HTTPException(400, "No peer reviewer is assigned to this task.")
        if requested == "completed" and owner:
            raise HTTPException(403, "You cannot approve your own task; wait for your assigned peer reviewer.")
        if not is_reviewer:
            action = "approve" if requested == "completed" else "request changes on"
            raise HTTPException(403, f"Only the assigned peer reviewer can {action} this task.")
    elif is_reviewer and previous == requested == "completed":
        # A retried approval must not release the reservation again.
        return with_delivery_status(db, [_task_out(task)])[0]
    elif not admin and not owner:
        raise HTTPException(403, "Task is not assigned to you")
    if requested not in STATUS_TRANSITIONS:
        raise HTTPException(400, "Invalid status")
    if previous == requested:
        return with_delivery_status(db, [_task_out(task)])[0]
    if requested not in STATUS_TRANSITIONS.get(previous, set()) or task.assigned_employee_id is None:
        raise HTTPException(400, f"Cannot change task status from {previous} to {requested}")

    now = datetime.now(timezone.utc)
    if requested == "in_progress" and task.started_at is None:
        task.started_at = now
    if requested == "completed":
        task.completed_at = now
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
        release(task, employee)
        task.is_blocked = False
        task.blocker_reason = None

    if previous == "in_progress" and requested == "in_review":
        reviewer = select_peer_reviewer(db, task)
        if reviewer:
            if reviewer.id == task.reviewer_id and reviewer.is_available:
                basis = "sticky re-review"
            elif matches_domain(reviewer, review_domains(db, task)):
                basis = "domain match"
            else:
                basis = "load-balanced fallback"
            audit(db, current_employee, "REVIEWER_ASSIGNED", task_id=task.id,
                  reviewer_id=reviewer.id, reviewer_name=reviewer.full_name, basis=basis)
        task.reviewer = reviewer

    task.status = requested
    extra = {}
    if previous == "in_review" and requested == "in_progress" and payload.note:
        extra["note"] = payload.note
        db.add(TaskComment(task_id=task.id, author_id=current_employee.id, body=payload.note))
        audit(db, current_employee, "TASK_COMMENT_ADDED", task_id=task.id)
    audit(db, current_employee, "TASK_STATUS_CHANGED", task_id=task.id,
          assigned_employee_id=task.assigned_employee_id, old_status=previous,
          new_status=requested, **extra)
    webhook = None
    if previous == "in_progress" and requested == "in_review" and task.reviewer:
        webhook = build_task_webhook_payload(task, current_employee, "PEER_REVIEW_REQUESTED")
    elif previous == "in_review" and requested == "in_progress":
        webhook = build_task_webhook_payload(task, current_employee, "TASK_CHANGES_REQUESTED", payload.note)
    return finish_task(db, task, webhook)
