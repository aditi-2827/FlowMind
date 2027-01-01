"""Add optional task reviewers without assigning or changing any existing owner."""
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import MetaData, Table, select, text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from backend.app.database import engine


def main():
    if engine.dialect.name != "postgresql":
        raise RuntimeError("PostgreSQL required")
    with engine.begin() as conn:
        execute = conn.exec_driver_sql
        execute("SET LOCAL lock_timeout = '10s'")
        execute("LOCK TABLE tasks IN ACCESS EXCLUSIVE MODE")
        execute("LOCK TABLE employees, audit_logs IN SHARE MODE")
        # Reuse the original column lists so the new nullable column is checked separately.
        metadata = MetaData()
        snapshots = {}
        for name in ("tasks", "employees", "audit_logs"):
            table = Table(name, metadata, autoload_with=conn)
            query = select(table).order_by(table.c.id)
            snapshots[name] = query, conn.execute(query).all()

        execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS reviewer_id INTEGER REFERENCES employees(id)")
        execute("CREATE INDEX IF NOT EXISTS ix_tasks_reviewer_id ON tasks (reviewer_id)")
        if not conn.scalar(text("""
            SELECT 1 FROM pg_constraint WHERE conrelid = 'tasks'::regclass
            AND conname = 'ck_tasks_reviewer_not_assignee'
        """)):
            execute("""
                ALTER TABLE tasks ADD CONSTRAINT ck_tasks_reviewer_not_assignee
                CHECK (reviewer_id IS NULL OR assigned_employee_id IS NULL OR reviewer_id <> assigned_employee_id)
            """)

        for name, (query, before) in snapshots.items():
            if conn.execute(query).all() != before:
                raise RuntimeError(f"Unexpected change to {name}, rolling back")
            print(f"PASS {name}: {len(before)} rows unchanged")
        reviewers = execute("SELECT count(reviewer_id) FROM tasks").scalar_one()
        if "reviewer_id" not in metadata.tables["tasks"].c and reviewers:
            raise RuntimeError("Expected newly added reviewers to be NULL")
        print("Tasks with a reviewer:", reviewers)
    print("Peer review migration committed.")


if __name__ == "__main__":
    main()
