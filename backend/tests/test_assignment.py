"""Exercise assignment rules with in-memory employees and no database."""

from types import SimpleNamespace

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
