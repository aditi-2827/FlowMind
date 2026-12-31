"""Add nullable task timing fields without backfilling historical records."""

import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import MetaData, Table, inspect, select, text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from backend.app.database import engine


def main():
    if engine.dialect.name != "postgresql":
        raise RuntimeError("This migration requires PostgreSQL.")

    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '10s'"))
        conn.execute(text("LOCK TABLE tasks IN ACCESS EXCLUSIVE MODE"))
        conn.execute(text("LOCK TABLE employees, audit_logs IN SHARE MODE"))
        snapshots = {}
        for name in ("tasks", "employees", "audit_logs"):
            table = Table(name, MetaData(), autoload_with=conn)
            query = select(table).order_by(table.c.id)
            snapshots[name] = query, conn.execute(query).all()

        conn.execute(text("""
            ALTER TABLE tasks
                ADD COLUMN IF NOT EXISTS started_at TIMESTAMP WITHOUT TIME ZONE,
                ADD COLUMN IF NOT EXISTS completed_at TIMESTAMP WITHOUT TIME ZONE,
                ADD COLUMN IF NOT EXISTS actual_minutes DOUBLE PRECISION
        """))
        columns = {c["name"]: c for c in inspect(conn).get_columns("tasks")}
        for name in ("started_at", "completed_at", "actual_minutes"):
            expected = "DOUBLE PRECISION" if name == "actual_minutes" else "TIMESTAMP WITHOUT TIME ZONE"
            if not columns[name]["nullable"] or columns[name]["type"].compile(dialect=conn.dialect) != expected:
                raise RuntimeError(f"Unexpected definition for {name}")

        for name, (query, before) in snapshots.items():
            if conn.execute(query).all() != before:
                raise RuntimeError(f"Unexpected change to {name}, rolling back")
            print(f"PASS {name}: {len(before)} rows unchanged")
        print("Verified task IDs:", [r.id for r in snapshots["tasks"][1] if r.id in (1, 2)])
    print("Committed nullable started_at, completed_at, actual_minutes")


if __name__ == "__main__":
    main()
