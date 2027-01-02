"""Sprint planning, ticket collaboration and role-scoped inboxes."""
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload, selectinload

from .. import schemas as schema
from ..auth import get_current_employee, require_admin
from ..database import get_db
from ..precision import round_half_up
from ..models import AuditLog, Employee, Space, Sprint, Task, TaskComment, WebhookDelivery, utc_now
from ..services.n8n_service import build_task_webhook_payload, dispatch_after_commit, with_delivery_status
from .tasks import (
    _task_out, as_utc, audit, check_space, finish_task, locked_staff, release, route_task,
    sprint_for_write, task_access, visible_tasks,
)

router = APIRouter(tags=["Workflow"])
Admin = Annotated[Employee, Depends(require_admin)]
User = Annotated[Employee, Depends(get_current_employee)]
DB = Annotated[Session, Depends(get_db)]
ACTIVE = {"assigned", "in_progress", "in_review"}


@router.get("/automations/deliveries", response_model=list[schema.DeliveryOut])
def deliveries(actor: Admin, db: DB, task_id: int | None = Query(None, ge=1),
               event_type: str | None = Query(None, min_length=1, max_length=64),
               status: schema.DeliveryStatus | None = None, limit: int = Query(50, ge=1, le=200)):
    query = db.query(WebhookDelivery)
    if task_id is not None:
        query = query.filter_by(task_id=task_id)
    if event_type is not None:
        query = query.filter_by(event_type=event_type)
    if status is not None:
        query = query.filter_by(status=status)
    return query.order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id.desc()).limit(limit).all()


@router.get("/spaces", response_model=list[schema.SpaceOut])
def spaces(actor: User, db: DB):
    groups = defaultdict(list)
    for task in visible_tasks(db, actor).with_entities(Task.space_id, Task.status, Task.is_blocked):
        groups[task.space_id].append(task)
    result = []
    for space in db.query(Space).order_by(Space.id):
        tasks = groups[space.id]
        result.append(schema.SpaceOut(
            id=space.id, key=space.key, name=space.name, description=space.description,
            default_categories=space.default_categories,
            backlog_count=sum(t.status == "backlog" for t in tasks),
            active_count=sum(t.status in ACTIVE for t in tasks),
            in_review_count=sum(t.status == "in_review" for t in tasks),
            blocked_count=sum(t.is_blocked for t in tasks),
        ))
    return result


def sprint_out(sprint, tasks):
    counts = Counter(t.status for t in tasks)
    return schema.SprintOut(
        id=sprint.id, name=sprint.name, space_id=sprint.space_id, goal=sprint.goal, status=sprint.status,
        start_date=as_utc(sprint.start_date) if sprint.start_date else None,
        end_date=as_utc(sprint.end_date) if sprint.end_date else None,
        created_at=as_utc(sprint.created_at),
        completed_at=as_utc(sprint.completed_at) if sprint.completed_at else None,
        task_counts=schema.SprintCounts(
            total=len(tasks), backlog=counts["backlog"], unassigned=counts["unassigned"],
            assigned=counts["assigned"], in_progress=counts["in_progress"],
            in_review=counts["in_review"], completed=counts["completed"],
            blocked=sum(t.is_blocked for t in tasks),
        ),
        total_estimated_minutes=round(sum(t.estimated_minutes for t in tasks), 2),
    )


@router.get("/sprints", response_model=list[schema.SprintOut])
def sprints(actor: User, db: DB):
    groups = defaultdict(list)
    tasks = db.query(Task)
    if actor.role != "admin":
        tasks = tasks.filter(Task.assigned_employee_id == actor.id)
    for task in tasks.with_entities(
        Task.sprint_id, Task.status, Task.is_blocked, Task.estimated_minutes
    ).filter(Task.sprint_id.isnot(None)):
        groups[task.sprint_id].append(task)
    rows = db.query(Sprint).order_by(Sprint.created_at.desc(), Sprint.id.desc()).all()
    rows.sort(key=lambda s: ("active", "planned", "completed").index(s.status))
    return [sprint_out(s, groups[s.id]) for s in rows]


@router.post("/sprints", response_model=schema.SprintOut, status_code=201)
def create_sprint(payload: schema.SprintCreate, actor: Admin, db: DB):
    check_space(db, payload.space_id)
    values = payload.model_dump()
    for field in ("start_date", "end_date"):
        if values[field]:
            values[field] = as_utc(values[field])
    if values["start_date"] and values["end_date"] and values["end_date"] <= values["start_date"]:
        raise HTTPException(400, "End date must follow start date")
    sprint = Sprint(**values)
    db.add(sprint)
    db.flush()
    audit(db, actor, "SPRINT_CREATED", sprint_id=sprint.id, name=sprint.name)
    result = sprint_out(sprint, [])
    db.commit()
    return result


def send_to_backlog(task, staff):
    if task.assigned_employee_id is not None:
        release(task, staff[task.assigned_employee_id])
    task.assigned_employee = None
    task.reviewer = None
    task.sprint_id = None
    task.status = "backlog"
    task.assignment_reason = "Awaiting assignment"
    task.started_at = None
    task.is_blocked = False
    task.blocker_reason = None


@router.patch("/tasks/{task_id}/sprint", response_model=schema.TaskOut)
def move_task(task_id: int, payload: schema.SprintMove, actor: Admin, db: DB):
    target = sprint_for_write(db, payload.sprint_id) if payload.sprint_id is not None else None
    task = task_access(db, task_id, actor, lock=True)
    if task.status == "completed":
        raise HTTPException(400, "Completed tasks cannot be moved")
    previous = task.sprint_id
    if target:
        if target.space_id is not None and task.space_id not in (None, target.space_id):
            raise HTTPException(400, "Task and sprint spaces differ")
        if task.space_id is None:
            task.space_id = target.space_id
        task.sprint_id = target.id
    else:
        send_to_backlog(task, {e.id: e for e in locked_staff(db)})
    audit(db, actor, "TASK_SPRINT_CHANGED", task_id=task.id, old_sprint_id=previous,
          sprint_id=task.sprint_id)
    return finish_task(db, task)


@router.post("/sprints/{sprint_id}/start", response_model=schema.SprintStarted)
def start_sprint(sprint_id: int, actor: Admin, db: DB):
    # Serialize competing starts in ID order before taking task and employee locks.
    rows = db.query(Sprint).order_by(Sprint.id).with_for_update().all()
    sprint = next((s for s in rows if s.id == sprint_id), None)
    if not sprint:
        raise HTTPException(404, "Sprint not found")
    if sprint.status != "planned" or any(s.status == "active" for s in rows):
        raise HTTPException(400, "Only a planned sprint can start when no sprint is active")
    sprint.start_date = sprint.start_date or utc_now()
    if sprint.end_date and as_utc(sprint.end_date) <= as_utc(sprint.start_date):
        raise HTTPException(400, "End date must follow start date")
    sprint.status = "active"
    tasks = (db.query(Task).options(selectinload(Task.space)).filter(Task.sprint_id == sprint_id)
             .order_by(Task.id).with_for_update().all())
    pending = [t for t in tasks if t.status in ("backlog", "unassigned")]
    priority = {"Critical": 0, "Moderate": 1, "Basic": 2}
    pending.sort(key=lambda t: priority[t.predicted_tier])
    staff = locked_staff(db)
    hooks = [route_task(db, actor, t, staff) for t in pending]
    assigned = sum(t.status == "assigned" for t in pending)
    escalated = len(pending) - assigned
    audit(db, actor, "SPRINT_STARTED", sprint_id=sprint_id, assigned_count=assigned, escalated_count=escalated)
    db.flush()
    summary = sprint_out(sprint, tasks)
    results = [_task_out(t) for t in pending]
    db.commit()
    dispatch_after_commit(db, hooks)
    with_delivery_status(db, results)
    return dict(sprint=summary, assigned_count=assigned, escalated_count=escalated, tasks=results)


@router.post("/sprints/{sprint_id}/complete", response_model=schema.SprintCompleted)
def complete_sprint(sprint_id: int, actor: Admin, db: DB):
    sprint = sprint_for_write(db, sprint_id)
    if sprint.status != "active":
        raise HTTPException(400, "Only an active sprint can be completed")
    tasks = db.query(Task).filter(Task.sprint_id == sprint_id).order_by(Task.id).with_for_update().all()
    staff = {e.id: e for e in locked_staff(db)}
    done = []
    for task in tasks:
        if task.status == "completed":
            done.append(task)
        else:
            send_to_backlog(task, staff)
            audit(db, actor, "TASK_ROLLED_OVER", task_id=task.id, old_sprint_id=sprint_id)
    sprint.status = "completed"
    sprint.completed_at = utc_now()
    counts = dict(completed_count=len(done), rolled_over_count=len(tasks) - len(done))
    audit(db, actor, "SPRINT_COMPLETED", sprint_id=sprint_id, **counts)
    result = sprint_out(sprint, done)
    db.commit()
    return dict(sprint=result, **counts)


@router.patch("/tasks/{task_id}/blocker", response_model=schema.TaskOut)
def blocker(task_id: int, payload: schema.BlockerUpdate, actor: User, db: DB):
    task = task_access(db, task_id, actor, lock=True)
    reason = (payload.blocker_reason or "").strip()
    if payload.is_blocked and (not reason or task.status == "completed"):
        raise HTTPException(400, "Blocking requires an unfinished task and a reason")
    newly_blocked = payload.is_blocked and not task.is_blocked
    task.is_blocked = payload.is_blocked
    task.blocker_reason = reason if payload.is_blocked else None
    audit(db, actor, "TASK_BLOCKED" if task.is_blocked else "TASK_UNBLOCKED",
          task_id=task_id, blocker_reason=task.blocker_reason)
    webhook = build_task_webhook_payload(task, actor, "TASK_BLOCKED") if newly_blocked else None
    return finish_task(db, task, webhook)


@router.patch("/tasks/{task_id}/reassign", response_model=schema.TaskOut)
def reassign(task_id: int, payload: schema.Reassignment, actor: Admin, db: DB):
    task = task_access(db, task_id, actor, lock=True)
    if task.status == "completed":
        raise HTTPException(400, "Completed tasks cannot be reassigned")
    staff = {e.id: e for e in locked_staff(db)}
    target = staff.get(payload.employee_id)
    previous = task.assigned_employee_id
    if target and previous == target.id:
        return finish_task(db, task)
    if not target or not target.is_available:
        raise HTTPException(400, "Select an available non-admin employee")
    needed = round_half_up(task.estimated_minutes)
    remaining = target.daily_capacity_minutes - target.current_workload_minutes
    if needed > remaining:
        raise HTTPException(400, "Cannot reassign: target employee does not have enough "
                            f"remaining capacity ({remaining}m free, {needed}m needed).")
    if previous is not None:
        release(task, staff[previous])
    target.current_workload_minutes += needed
    task.reviewer = None
    task.assigned_employee = target
    reset = {}
    if task.status == "in_review":
        reset = {"old_status": task.status, "new_status": "assigned"}
        task.started_at = None
        task.status = "assigned"
    elif task.status in ("backlog", "unassigned"):
        task.status = "assigned"
    task.assignment_reason = "Manual override: " + payload.reason
    audit(db, actor, "TASK_REASSIGNED", task_id=task_id, previous_employee_id=previous,
          assigned_employee_id=target.id, reason=payload.reason, **reset)
    return finish_task(db, task)


@router.patch("/auth/me/availability", response_model=schema.UserProfile)
def update_my_availability(payload: schema.Availability, actor: User, db: DB):
    # Read the latest value under the same row lock used by admin availability changes.
    db.refresh(actor, with_for_update=True)
    if actor.role == "admin":
        raise HTTPException(400, "Administrator accounts cannot toggle task availability.")
    previous = actor.is_available
    if previous != payload.is_available:
        actor.is_available = payload.is_available
        audit(db, actor, "EMPLOYEE_AVAILABILITY_CHANGED", employee_id=actor.id,
              old_is_available=previous, is_available=actor.is_available, self_update=True)
    result = schema.UserProfile.model_validate(actor)
    db.commit()
    return result


@router.patch("/employees/{employee_id}/availability", response_model=schema.EmployeeOut)
def availability(employee_id: int, payload: schema.Availability, actor: Admin, db: DB):
    employee = db.query(Employee).filter(Employee.id == employee_id).with_for_update().one_or_none()
    if not employee:
        raise HTTPException(404, "Employee not found")
    if employee.role == "admin":
        raise HTTPException(400, "Admin accounts cannot be assigned tasks")
    employee.is_available = payload.is_available
    audit(db, actor, "EMPLOYEE_AVAILABILITY_CHANGED", employee_id=employee_id,
          is_available=employee.is_available)
    result = schema.EmployeeOut.model_validate(employee)
    db.commit()
    return result


def comment_out(comment):
    return schema.CommentOut(
        id=comment.id, task_id=comment.task_id, author_id=comment.author_id,
        author_username=comment.author.username, author_full_name=comment.author.full_name,
        author_role=comment.author.role, body=comment.body, created_at=as_utc(comment.created_at),
    )


@router.get("/tasks/{task_id}/comments", response_model=list[schema.CommentOut])
def comments(task_id: int, actor: User, db: DB):
    task_access(db, task_id, actor, collaboration=True)
    rows = (db.query(TaskComment).options(joinedload(TaskComment.author))
            .filter(TaskComment.task_id == task_id).order_by(TaskComment.created_at, TaskComment.id))
    return [comment_out(row) for row in rows]


@router.post("/tasks/{task_id}/comments", response_model=schema.CommentOut, status_code=201)
def add_comment(task_id: int, payload: schema.CommentCreate, actor: User, db: DB):
    task_access(db, task_id, actor, lock=True, collaboration=True)
    comment = TaskComment(task_id=task_id, author=actor, body=payload.body)
    db.add(comment)
    db.flush()
    audit(db, actor, "TASK_COMMENT_ADDED", task_id=task_id, comment_id=comment.id)
    result = comment_out(comment)
    db.commit()
    return result


def task_events(db, kinds=None):
    query = db.query(AuditLog).filter(
        AuditLog.event_type.startswith("TASK_") | (AuditLog.event_type == "REVIEWER_ASSIGNED"))
    if kinds:
        query = query.filter(AuditLog.event_type.in_(kinds))
    for row in query.order_by(AuditLog.timestamp, AuditLog.id):
        try:
            details = json.loads(row.details)
        except ValueError:
            continue
        if isinstance(details, dict) and "task_id" in details:
            yield row, details


@router.get("/tasks/{task_id}/activity", response_model=list[schema.ActivityOut])
def activity(task_id: int, actor: User, db: DB):
    task_access(db, task_id, actor, collaboration=True)
    return [schema.ActivityOut(id=row.id, event_type=row.event_type, actor=row.actor,
                               details=row.details, timestamp=as_utc(row.timestamp))
            for row, details in task_events(db) if details["task_id"] == task_id]


@router.get("/notifications", response_model=schema.Inbox)
def notifications(actor: User, db: DB):
    """Recent means assigned within 24 hours, including reassignment of older tickets."""
    now = datetime.now(timezone.utc)
    admin = actor.role == "admin"
    tasks = visible_tasks(db, actor).filter(Task.status != "completed")
    if not admin:
        tasks = tasks.options(joinedload(Task.assigned_employee)).filter(
            ((Task.assigned_employee_id == actor.id) & Task.status.in_(("assigned", "in_progress"))) |
            ((Task.reviewer_id == actor.id) & (Task.status == "in_review")))
    assigned_at = {}
    requested_at = {}
    if not admin:
        for row, details in task_events(db, ("TASK_ASSIGNED", "TASK_REASSIGNED", "REVIEWER_ASSIGNED")):
            if details.get("reviewer_id") == actor.id:
                requested_at[details["task_id"]] = as_utc(row.timestamp)
            if details.get("assigned_employee_id") == actor.id:
                assigned_at[details["task_id"]] = as_utc(row.timestamp)
    items = []
    for task in tasks:
        created = as_utc(task.created_at)
        deadline = as_utc(task.suggested_deadline_utc)

        def add(kind, severity, message, when):
            items.append(schema.Notification(id=f"{kind}-{task.id}", task_id=task.id,
                         title=task.title, kind=kind, severity=severity, message=message, created_at=when))

        if not admin and task.reviewer_id == actor.id:
            owner = task.assigned_employee.full_name if task.assigned_employee else "Unassigned"
            add("peer_review_requested", "info", f"FM-{task.id}: {owner} requested your review",
                requested_at.get(task.id, created))
            continue
        if task.is_blocked:
            add("blocked", "high", task.blocker_reason or "Blocked", created)
        if admin and task.status == "in_review":
            add("review", "info", "Waiting for approval", created)
        if admin and task.status == "unassigned":
            add("escalated", "high", task.assignment_reason, created)
        if task.status != "backlog" and deadline < now:
            add("overdue", "high", "Deadline passed", deadline)
        elif not admin and deadline - now <= (deadline - created) / 4:
            add("due_soon", "warning", "Final quarter of the deadline window", deadline - (deadline - created) / 4)
        assigned = assigned_at.get(task.id, created)
        if not admin and now - timedelta(days=1) <= assigned <= now:
            add("assigned", "info", "Recently assigned to you", assigned)
    items.sort(key=lambda item: item.created_at, reverse=True)
    return schema.Inbox(count=len(items), items=items)
