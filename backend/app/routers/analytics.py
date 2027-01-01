from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal

from ..precision import round_half_up
from fastapi import Query, APIRouter, Depends
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..database import get_db
from ..models import Employee, Task
from ..schemas import AnalyticsResponse, DurationComparison, EmployeeAnalytics
from .tasks import as_utc


router = APIRouter(tags=["Analytics"])


def _average(values):
    return round_half_up(sum(Decimal(str(v)) for v in values) / len(values), 2) if values else None


def _employee_metrics(employee, tasks, now):
    active = [t for t in tasks if t.status in ("assigned", "in_progress", "in_review")]
    completed = [t for t in tasks if t.status == "completed"]
    timed = [t for t in completed if t.completed_at is not None]
    timely = sum(as_utc(t.completed_at) <= as_utc(t.suggested_deadline_utc) for t in timed)
    capacity = employee.daily_capacity_minutes
    used = employee.current_workload_minutes
    return EmployeeAnalytics(
        employee_id=employee.id, username=employee.username, full_name=employee.full_name,
        skill_tier=employee.skill_tier, is_available=employee.is_available,
        current_workload_minutes=used, daily_capacity_minutes=capacity,
        utilization_pct=round_half_up(Decimal(100) * used / capacity, 2) if capacity > 0 else 0,
        assigned_count=len(active), completed_count=len(completed),
        overdue_active_count=sum(as_utc(t.suggested_deadline_utc) < now for t in active),
        on_time_completed=timely, late_completed=len(timed) - timely,
        on_time_rate_pct=round_half_up(Decimal(100) * timely / len(timed), 2) if timed else None,
        avg_estimated_minutes=_average([t.estimated_minutes for t in tasks]),
        avg_actual_minutes=_average([t.actual_minutes for t in completed if t.actual_minutes is not None]),
    )


@router.get("/analytics", response_model=AnalyticsResponse)
def analytics(
    space_id: int | None = Query(None, ge=1), sprint_id: int | None = Query(None, ge=1),
    current_employee: Employee = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Summarize all tasks. Only recorded completions contribute to delivery rates."""
    now = datetime.now(timezone.utc)
    query = db.query(
        Task.assigned_employee_id, Task.is_blocked,
        Task.id, Task.title, Task.status, Task.predicted_tier, Task.classification_confidence,
        Task.estimated_minutes, Task.actual_minutes, Task.completed_at, Task.suggested_deadline_utc,
    )
    if space_id is not None:
        query = query.filter(Task.space_id == space_id)
    if sprint_id is not None:
        query = query.filter(Task.sprint_id == sprint_id)
    tasks = query.order_by(Task.completed_at.desc(), Task.id.desc()).all()
    employees = db.query(
        Employee.id, Employee.username, Employee.full_name, Employee.skill_tier,
        Employee.is_available, Employee.current_workload_minutes, Employee.daily_capacity_minutes,
    ).filter(Employee.role != "admin").all()
    counts = Counter(t.status for t in tasks)
    tiers = Counter(t.predicted_tier for t in tasks)
    overdue = on_time = late = 0
    comparisons = []
    by_owner = defaultdict(list)
    for task in tasks:
        by_owner[task.assigned_employee_id].append(task)
        deadline = as_utc(task.suggested_deadline_utc)
        if task.status != "completed":
            overdue += task.status != "backlog" and deadline < now
            continue
        if task.completed_at is None:
            continue  # Historical completion with unknown delivery time.
        completed = as_utc(task.completed_at)
        timely = completed <= deadline
        on_time += timely
        late += not timely
        if task.actual_minutes is not None:
            comparisons.append(DurationComparison(
                task_id=task.id, title=task.title, predicted_tier=task.predicted_tier,
                estimated_minutes=task.estimated_minutes, actual_minutes=task.actual_minutes,
                on_time=timely, completed_at=completed,
            ))

    utilization = [
        100 * e.current_workload_minutes / e.daily_capacity_minutes
        for e in employees if e.daily_capacity_minutes > 0
    ]
    available = sum(e.is_available for e in employees)
    breakdown = [_employee_metrics(e, by_owner[e.id], now) for e in employees]
    breakdown.sort(key=lambda row: (-row.utilization_pct, row.full_name.casefold(), row.employee_id))
    return {
        "per_employee": breakdown,
        "task_counts": {
            "backlog": counts["backlog"], "in_review": counts["in_review"],
            "blocked_active": sum(t.is_blocked and t.status not in ("completed", "backlog") for t in tasks),
            "total": len(tasks), "assigned": counts["assigned"],
            "in_progress": counts["in_progress"], "completed": counts["completed"],
            "unassigned": counts["unassigned"], "overdue_active": overdue,
        },
        "delivery_metrics": {
            "on_time_completed": on_time, "late_completed": late,
            "on_time_rate_pct": round_half_up(Decimal(100) * on_time / (on_time + late), 2) if on_time + late else None,
            "avg_confidence_pct": _average([100 * Decimal(str(t.classification_confidence)) for t in tasks]),
        },
        "duration_accuracy": {
            "avg_estimated_minutes": _average([t.estimated_minutes for t in tasks]),
            "avg_actual_minutes": _average([t.actual_minutes for t in comparisons]),
            "mae_minutes": _average([abs(Decimal(str(t.estimated_minutes)) - Decimal(str(t.actual_minutes))) for t in comparisons]),
            "predicted_vs_actual": comparisons,
        },
        "tier_distribution": [{"tier": tier, "count": tiers[tier]} for tier in sorted(tiers)],
        "workload_summary": {
            "avg_utilization_pct": _average(utilization),
            "available_employees": available,
            "unavailable_employees": len(employees) - available,
            "near_capacity_employees": sum(pct >= 80 for pct in utilization),
        },
    }
