"""Exercise assignment rules with in-memory employees and no database."""

from itertools import permutations
from types import SimpleNamespace

import pytest

from backend.app.services.assignment_service import select_best_employee


def employee(
    employee_id: int,
    tier: str,
    *,
    load: int = 0,
    capacity: int = 480,
    tags: str = "",
    available: bool = True,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=employee_id,
        username=f"user{employee_id}",
        skill_tier=tier,
        current_workload_minutes=load,
        daily_capacity_minutes=capacity,
        specializations=tags,
        is_available=available,
    )


def test_critical_requires_available_senior_with_capacity():
    eligible = employee(4, "Senior", load=120)
    team = [
        employee(1, "senior", available=False, tags="security"),
        employee(2, "senior", load=450, tags="security"),
        employee(3, "intermediate", tags="security"),
        eligible,
    ]
    winner, _ = select_best_employee(team, "CRITICAL", 60, "security")
    assert winner is eligible


def test_moderate_prefers_matching_intermediate():
    specialist = employee(2, "intermediate", tags="backend,api")
    senior = employee(1, "senior", tags="api")
    winner, reason = select_best_employee([senior, specialist], "Moderate", 60, "api")
    assert winner is specialist
    assert "exact tier fit" in reason
    assert "100.0/100" in reason


def test_basic_prefers_free_junior():
    junior = employee(3, "junior")
    team = [employee(1, "senior"), employee(2, "intermediate"), junior]
    winner, reason = select_best_employee(team, "Basic", 30)
    assert winner is junior
    assert "60.0/100" in reason


@pytest.mark.parametrize("load, score", [(0, "100.0"), (48, "97.0")])
def test_specialization_adds_forty_points(load, score):
    specialist = employee(2, "senior", load=load, tags="data, ML ,python")
    other = employee(1, "senior", tags="html")
    winner, reason = select_best_employee([other, specialist], "Critical", 30, " ml ")
    assert winner is specialist
    assert f"score {score}/100" in reason
    assert "specialization match 'ml'" in reason


def test_exact_capacity_allowed_one_minute_over_rejected():
    senior = employee(1, "senior", load=420)
    assert select_best_employee([senior], "Critical", 60)[0] is senior
    assert select_best_employee([senior], "Critical", 61)[0] is None


def test_equal_scores_prefer_lower_workload_then_lower_id():
    # Each employee has 75% free capacity. The lowest ID has a higher workload.
    winner = employee(2, "senior", load=60, capacity=240)
    team = [employee(1, "senior", load=120), winner, employee(3, "senior", load=60, capacity=240)]
    for order in permutations(team):
        assert select_best_employee(order, "Critical", 60)[0] is winner


@pytest.mark.parametrize(
    "team, reason_fragment",
    [
        ([employee(1, "senior", available=False)], "available"),
        ([employee(1, "intermediate")], "skill"),
        ([employee(1, "junior"), employee(2, "senior", load=450)], "capacity"),
    ],
    ids=["unavailable", "insufficient-skill", "insufficient-capacity"],
)
def test_escalation_explains_failed_constraint(team, reason_fragment):
    winner, reason = select_best_employee(team, "Critical", 60)
    assert winner is None
    assert reason.startswith("Escalated")
    assert reason_fragment in reason.lower()


def test_invalid_tier_raises_value_error():
    with pytest.raises(ValueError, match="Basic, Moderate or Critical"):
        select_best_employee([employee(1, "senior")], "Urgent", 60)


@pytest.mark.parametrize("minutes", [0, -1, float("nan")])
def test_invalid_duration_raises_value_error(minutes):
    with pytest.raises(ValueError, match="finite and positive"):
        select_best_employee([employee(1, "senior")], "Basic", minutes)


def test_selection_preserves_all_workloads():
    team = [employee(1, "intermediate", load=80), employee(2, "senior", load=100)]
    before = [person.current_workload_minutes for person in team]
    assert select_best_employee(team, "Moderate", 45)[0] is team[0]
    assert [person.current_workload_minutes for person in team] == before
