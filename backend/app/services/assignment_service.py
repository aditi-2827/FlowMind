"""Rank employees without database access or workload changes."""

from ..precision import round_half_up
from math import isfinite
from typing import TYPE_CHECKING, Iterable, Optional

if TYPE_CHECKING:
    from ..models import Employee


TASK_RANK = {"basic": 0, "moderate": 1, "critical": 2}
SKILL_RANK = {"junior": 0, "intermediate": 1, "senior": 2}
TIER_POINTS = (30, 15, 5)
TIER_REASONS = ("exact tier fit", "one tier above", "two tiers above")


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
