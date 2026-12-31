"""Seed the dedicated admin using FLOWMIND_ADMIN_PASSWORD or an interactive prompt."""

import os
import sys
from getpass import getpass
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import select, text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from backend.app.auth import hash_password
from backend.app.database import engine
from backend.app.models import Employee, Task


def main():
    if engine.dialect.name != "postgresql":
        raise RuntimeError("PostgreSQL required")
    employees = Employee.__table__
    tasks = Task.__table__
    lookup = select(employees).where(employees.c.username == "admin")
    with engine.connect() as conn:
        exists = conn.execute(lookup).first()
    if not exists:
        password = os.getenv("FLOWMIND_ADMIN_PASSWORD") or getpass("Initial admin password: ")
        if not password:
            raise ValueError("An initial admin password is required")
        hashed = hash_password(password)

    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '10s'"))
        conn.execute(text("LOCK TABLE tasks, employees IN SHARE ROW EXCLUSIVE MODE"))
        task_query = select(tasks).order_by(tasks.c.id)
        employee_query = select(employees).order_by(employees.c.id)
        before_tasks = conn.execute(task_query).all()
        before_staff = conn.execute(employee_query).all()
        admin = conn.execute(lookup).first()
        if not admin:
            if exists:
                raise RuntimeError("Account changed during setup. Retry.")
            conn.execute(employees.insert().values(
                username="admin", full_name="System Admin", role="admin", hashed_password=hashed,
                is_available=False, skill_tier="admin", daily_capacity_minutes=0,
                current_workload_minutes=0, specializations="",
            ))
            admin = conn.execute(lookup).one()
        if admin.role != "admin" or admin.is_available or admin.full_name != "System Admin":
            raise RuntimeError("Conflicting admin account. No existing account was changed.")
        original_ids = [row.id for row in before_staff]
        if conn.execute(employee_query.where(employees.c.id.in_(original_ids))).all() != before_staff:
            raise RuntimeError("Existing employee values changed")
        if conn.execute(task_query).all() != before_tasks:
            raise RuntimeError("Existing task values changed")
    print(f"Verified admin #{admin.id}, unavailable for assignment")
    print(f"Unchanged employees: {len(before_staff)}. Unchanged task IDs: {[t.id for t in before_tasks]}")


if __name__ == "__main__":
    main()
