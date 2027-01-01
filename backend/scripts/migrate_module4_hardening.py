"""Harden existing PostgreSQL installations without rewriting business values."""
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import CheckConstraint, text
from sqlalchemy.schema import AddConstraint

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from backend.app.database import engine
from backend.app.models import Employee, Task

TIMESTAMPS = {
    "tasks": ("created_at", "started_at", "completed_at", "suggested_deadline_utc"),
    "sprints": ("created_at", "completed_at", "start_date", "end_date"),
    "task_comments": ("created_at",),
    "audit_logs": ("timestamp",),
}
INDEXES = {
    "tasks": ("space_id", "sprint_id", "assigned_employee_id"),
    "sprints": ("space_id",),
    "task_comments": ("author_id",),
}


def snapshot(conn):
    def normalize(value):
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    return {
        table: [tuple(map(normalize, row)) for row in conn.exec_driver_sql(
            f"SELECT * FROM {table} ORDER BY id")]
        for table in ("employees", "spaces", *TIMESTAMPS)
    }


def main():
    if engine.dialect.name != "postgresql":
        raise RuntimeError("PostgreSQL required")
    with engine.begin() as conn:
        execute = conn.exec_driver_sql
        execute("SET LOCAL lock_timeout = '10s'")
        execute("SET LOCAL TIME ZONE 'UTC'")
        execute("LOCK TABLE tasks, employees, spaces, sprints, task_comments, audit_logs "
                "IN ACCESS EXCLUSIVE MODE")
        before = snapshot(conn)
        columns = {(table, column): (kind, precision, scale, nullable)
                   for table, column, kind, precision, scale, nullable in execute(
                       "SELECT table_name, column_name, data_type, numeric_precision, "
                       "numeric_scale, is_nullable FROM information_schema.columns "
                       "WHERE table_schema = current_schema()")}
        if columns["employees", "current_workload_minutes"][:3] != ("numeric", 10, 2):
            execute("ALTER TABLE employees ALTER COLUMN current_workload_minutes TYPE NUMERIC(10,2)")
        for table, names in TIMESTAMPS.items():
            for column in names:
                kind = columns[table, column][0]
                if kind == "timestamp without time zone":
                    execute(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE TIMESTAMPTZ "
                            f"USING {column} AT TIME ZONE 'UTC'")
                elif kind != "timestamp with time zone":
                    raise RuntimeError(f"Unexpected type for {table}.{column}: {kind}")
        for column in ("role", "skill_tier"):
            if columns["employees", column][3] == "YES":
                execute(f"ALTER TABLE employees ALTER COLUMN {column} SET NOT NULL")
        for model in (Employee, Task):
            for check in model.__table__.constraints:
                if isinstance(check, CheckConstraint) and not conn.scalar(text(
                    "SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass(:table) AND conname = :name"
                ), {"table": model.__tablename__, "name": check.name}):
                    conn.execute(AddConstraint(check))
        for table, names in INDEXES.items():
            for column in names:
                execute(f"CREATE INDEX IF NOT EXISTS ix_{table}_{column} ON {table} ({column})")
        if snapshot(conn) != before:
            raise RuntimeError("Migration changed row values, rolling back")
        print("Verified unchanged rows:", {table: len(rows) for table, rows in before.items()})
    print("Hardening migration committed.")


if __name__ == "__main__":
    main()
