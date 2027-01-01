"""Rank task owners and peer reviewers without changing workloads."""

from ..precision import round_half_up
from math import isfinite
from typing import TYPE_CHECKING, Iterable, Optional

if TYPE_CHECKING:
    from ..models import Employee


TASK_RANK = {"basic": 0, "moderate": 1, "critical": 2}
SKILL_RANK = {"junior": 0, "intermediate": 1, "senior": 2}
TIER_POINTS = (30, 15, 5)
TIER_REASONS = ("exact tier fit", "one tier above", "two tiers above")


def _tags(value):
    return {tag.strip().casefold() for tag in (value or "").split(",") if tag.strip()}


def task_domains(category, default_categories):
    return _tags(category) | _tags(default_categories)


def review_domains(db, task):
    from ..models import Space

    space = db.get(Space, task.space_id) if task.space_id is not None else None
    return task_domains(task.category, space.default_categories if space else None)


def matches_domain(employee, domains):
    return bool(_tags(employee.specializations) & domains)


def select_peer_reviewer(db, task) -> Optional["Employee"]:
    from sqlalchemy import func
    from ..models import Employee, Task

    # Lock in the same order as assignment, then count reviews after any competing commit.
    peers = (db.query(Employee).filter(Employee.role != "admin", Employee.id != task.assigned_employee_id)
             .order_by(Employee.id).populate_existing().with_for_update().all())
    available = [peer for peer in peers if peer.is_available]
    for peer in available:
        if peer.id == task.reviewer_id:
            return peer
    if not peers:
        return None

    domains = review_domains(db, task)
    counts = dict(db.query(Task.reviewer_id, func.count(Task.id))
                  .filter(Task.status == "in_review", Task.reviewer_id.isnot(None))
                  .group_by(Task.reviewer_id).all())
    return min(available or peers, key=lambda peer: (
        not matches_domain(peer, domains),
        counts.get(peer.id, 0),
        -SKILL_RANK.get(peer.skill_tier.strip().casefold(), -1),
        peer.current_workload_minutes,
        peer.id,
    ))


def select_best_employee(
    employees: Iterable["Employee"],
    predicted_tier: str,
    estimated_minutes: float,
    category: str = "",
) -> tuple[Optional["Employee"], str]:
    """Return the highest-scoring eligible employee and an audit explanation."""
    tier = predicted_tier.strip().casefold()
    if tier not in TASK_RANK:
        raise ValueError("Expected Basic, Moderate or Critical.")
    if not isfinite(estimated_minutes) or estimated_minutes <= 0:
        raise ValueError("Estimated minutes must be finite and positive.")

    tag = category.strip().casefold()
    available = [
        e for e in employees
        if getattr(e, "role", "employee") != "admin" and e.is_available is True
    ]
    if not available:
        return None, "Escalated: no employee is available."

    qualified = [
        e for e in available
        if SKILL_RANK.get((e.skill_tier or "").strip().casefold(), -1) >= TASK_RANK[tier]
    ]
    if not qualified:
        return None, f"Escalated: no available employee meets the {tier} skill requirement."

    needed = round_half_up(estimated_minutes)
    candidates = []
    for employee in qualified:
        load = round_half_up(employee.current_workload_minutes)
        capacity = employee.daily_capacity_minutes
        if capacity <= 0 or load + needed > capacity:
            continue

        skill = employee.skill_tier.strip().casefold()
        gap = SKILL_RANK[skill] - TASK_RANK[tier]
        tags = {part.strip().casefold() for part in employee.specializations.split(",")}
        match = bool(tag) and tag in tags
        score = (40 if match else 0) + TIER_POINTS[gap] + 30 * (1 - load / capacity)
        specialization = f"specialization match '{tag}'" if match else "no specialization match"
        reason = (
            f"Assigned to {employee.username} ({skill}): score {score:.1f}/100 "
            f"[{TIER_REASONS[gap]}, {specialization}, workload {load}/{capacity} min]."
        )
        candidates.append(((-score, load, employee.id), employee, reason))

    if not candidates:
        return None, (
            f"Escalated: no available, qualified employee has {estimated_minutes:g} "
            "minutes of remaining capacity."
        )

    _, winner, reason = min(candidates, key=lambda candidate: candidate[0])
    return winner, reason
