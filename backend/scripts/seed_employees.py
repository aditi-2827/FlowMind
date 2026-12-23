"""Seed local PostgreSQL demo accounts for autonomous assignment tests."""

import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from backend.app.auth import hash_password
from backend.app.database import engine
from backend.app.models import Employee


DEMO_PASSWORD = "FlowMind@123"
# Username, full name, skill tier, specializations, workload in minutes, availability.
EMPLOYEES = [
    ("arjun", "Arjun Mehta", "senior", "backend,database,security", 420, True),
    ("neha", "Neha Rao", "senior", "devops,cloud,infrastructure", 60, False),
    ("kabir", "Kabir Khan", "senior", "ml,data,python", 120, True),
    ("riya", "Riya Shah", "intermediate", "frontend,ui,react", 90, True),
    ("vikram", "Vikram Joshi", "intermediate", "backend,api,testing", 30, True),
    ("isha", "Isha Patel", "intermediate", "data,analytics,sql", 240, True),
    ("aman", "Aman Verma", "junior", "frontend,css,docs", 0, True),
    ("sana", "Sana Ali", "junior", "qa,testing,bugfix", 180, True),
]


def main() -> None:
    """Insert missing usernames in one transaction and display the full roster."""
    if engine.dialect.name != "postgresql":
        raise RuntimeError("This seeder requires PostgreSQL.")
    inserted = 0
    with engine.begin() as conn:
        existing = set(conn.scalars(select(Employee.username)))
        for username, name, tier, skills, workload, available in EMPLOYEES:
            if username in existing:
                continue
            # Skip a concurrent signup even if it occurred after the initial lookup.
            statement = insert(Employee).values(
                username=username, full_name=name, skill_tier=tier,
                specializations=skills, current_workload_minutes=workload,
                daily_capacity_minutes=480, is_available=available,
                hashed_password=hash_password(DEMO_PASSWORD),
            ).on_conflict_do_nothing(index_elements=[Employee.username]).returning(Employee.id)
            if conn.scalar(statement) is not None:
                inserted += 1

        rows = conn.execute(select(
            Employee.username, Employee.skill_tier, Employee.specializations,
            Employee.current_workload_minutes, Employee.daily_capacity_minutes,
            Employee.is_available,
        ).order_by(Employee.id)).all()

    print(f"Inserted {inserted} | Skipped {len(EMPLOYEES) - inserted} | Total {len(rows)}")
    header = f"{'username':<14} {'skill_tier':<14} {'specializations':<30} {'load/cap (min)':<16} is_available"
    print(header)
    print("-" * len(header))
    for username, tier, skills, load, capacity, available in rows:
        usage = f"{load}/{capacity}"
        print(f"{username:<14} {tier or '-':<14} {skills or '-':<30} {usage:<16} {available}")


if __name__ == "__main__":
    main()
