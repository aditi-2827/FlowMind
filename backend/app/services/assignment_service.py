"""Rank employees without database access or workload changes."""

from math import isfinite
from typing import TYPE_CHECKING, Iterable, Optional

if TYPE_CHECKING:
    from ..models import Employee


TASK_RANK = {"basic": 0, "moderate": 1, "critical": 2}
SKILL_RANK = {"junior": 0, "intermediate": 1, "senior": 2}
TIER_POINTS = (30, 15, 5)
TIER_REASONS = ("exact tier fit", "one tier above", "two tiers above")


def _validate_inputs(predicted_tier: str, estimated_minutes: float) -> str:
    tier = predicted_tier.strip().casefold()
    if tier not in TASK_RANK:
        raise ValueError("Expected Basic, Moderate or Critical.")
    if not isfinite(estimated_minutes) or estimated_minutes <= 0:
        raise ValueError("Estimated minutes must be finite and positive.")
    return tier

def _eligible_employees(employees: Iterable["Employee"], tier: str, estimated_minutes: float):
    available = [e for e in employees if e.is_available is True]
    if not available:
        return None, "Escalated: no employee is available."

    qualified = [
        e for e in available
        if SKILL_RANK.get((e.skill_tier or "").strip().casefold(), -1) >= TASK_RANK[tier]
    ]
    if not qualified:
        return None, f"Escalated: no available employee meets the {tier} skill requirement."

    candidates = []
    for employee in qualified:
        load = employee.current_workload_minutes
        capacity = employee.daily_capacity_minutes
        if capacity <= 0 or load + estimated_minutes > capacity:
            continue

        candidates.append(employee)

    if not candidates:
        return None, (
            f"Escalated: no available, qualified employee has {estimated_minutes:g} "
            "minutes of remaining capacity."
        )

    return candidates, ""
