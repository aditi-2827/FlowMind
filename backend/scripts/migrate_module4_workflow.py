"""Install workflow tables and seed the initial sprint exactly once."""
import sys
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import MetaData, Table, select, text
from sqlalchemy.dialects.postgresql import insert

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from backend.app.database import Base, engine
from backend.app.models import Space, Sprint, TaskComment, utc_now

SPACES = [
    ("ENG", "Backend & Data", "backend,database,api,ml,data,python,sql,analytics"),
    ("WEB", "Frontend & UI", "frontend,ui,react,css"),
    ("INF", "DevOps & Security", "devops,cloud,infrastructure,security"),
    ("QAD", "QA & Docs", "qa,testing,bugfix,docs"),
]


def main():
    if engine.dialect.name != "postgresql":
        raise RuntimeError("PostgreSQL required")
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '10s'"))
        conn.execute(text("LOCK TABLE tasks IN ACCESS EXCLUSIVE MODE"))
        conn.execute(text("LOCK TABLE employees, audit_logs IN SHARE MODE"))
        snapshots = {}
        for name in ("tasks", "employees", "audit_logs"):
            table = Table(name, MetaData(), autoload_with=conn)
            query = select(table).order_by(table.c.id)
            snapshots[name] = query, conn.execute(query).all()

        Base.metadata.create_all(conn, tables=[m.__table__ for m in (Space, Sprint, TaskComment)])
        conn.execute(text("""
            ALTER TABLE tasks
              ADD COLUMN IF NOT EXISTS space_id INTEGER REFERENCES spaces(id),
              ADD COLUMN IF NOT EXISTS sprint_id INTEGER REFERENCES sprints(id),
              ADD COLUMN IF NOT EXISTS work_type VARCHAR,
              ADD COLUMN IF NOT EXISTS is_blocked BOOLEAN NOT NULL DEFAULT FALSE,
              ADD COLUMN IF NOT EXISTS blocker_reason TEXT
        """))
        conn.execute(text("LOCK TABLE sprints, spaces IN SHARE ROW EXCLUSIVE MODE"))
        for key, name, categories in SPACES:
            if conn.scalar(select(Space.id).where(Space.key == key)) is not None:
                continue
            conn.execute(insert(Space).values(key=key, name=name, description=name,
                         default_categories=categories).on_conflict_do_nothing(index_elements=["key"]))
        eng = conn.scalar(select(Space.id).where(Space.key == "ENG"))
        if conn.scalar(select(Sprint.id).limit(1)) is None:
            now = utc_now()
            sprint_id = conn.scalar(insert(Sprint).values(
                name="Sprint 1 — Core Stability", status="active",
                start_date=now, end_date=now + timedelta(days=14),
            ).returning(Sprint.id))
            conn.execute(text("""
                UPDATE tasks SET space_id=:space, sprint_id=:sprint,
                    work_type=COALESCE(work_type, CASE WHEN id=1 THEN 'bug' ELSE 'task' END)
                WHERE id IN (1,2)
            """), {"space": eng, "sprint": sprint_id})
        conn.execute(text("UPDATE tasks SET work_type='task' WHERE work_type IS NULL"))
        conn.execute(text("ALTER TABLE tasks ALTER COLUMN work_type SET DEFAULT 'task', "
                          "ALTER COLUMN work_type SET NOT NULL"))
        for name, (query, before) in snapshots.items():
            if conn.execute(query).all() != before:
                raise RuntimeError(f"Unexpected change to existing {name} values, rolling back")
            print(f"PASS {name}: {len(before)} rows, all original columns unchanged")
        print("Spaces:", ", ".join(conn.scalars(select(Space.key).order_by(Space.id))))
        print("Sprints:", conn.execute(select(Sprint.id, Sprint.name, Sprint.status)).all())
        print("Tasks (id, space, sprint, type, status, owner, estimate):", conn.execute(text("""
            SELECT t.id, s.key, t.sprint_id, t.work_type, t.status, t.assigned_employee_id,
                   t.estimated_minutes FROM tasks t LEFT JOIN spaces s ON s.id=t.space_id
            WHERE t.id IN (1,2) ORDER BY t.id
        """)).all())
        print("Accounts:", conn.execute(text(
            "SELECT role, count(*) FROM employees GROUP BY role ORDER BY role")).all())
    print("Workflow migration committed.")


if __name__ == "__main__":
    main()
