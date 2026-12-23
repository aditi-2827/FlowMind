"""Add Module 3 tables and employee capacity fields to PostgreSQL."""

import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import MetaData, Table, inspect, select, text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from backend.app.database import Base, engine
from backend.app.models import AuditLog, Employee, Task


def main() -> None:
    if engine.dialect.name != "postgresql":
        raise RuntimeError("This migration requires PostgreSQL.")

    Base.metadata.create_all(bind=engine)
    print("PostgreSQL: create_all complete")
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '10s'"))
        conn.execute(text("LOCK TABLE employees, audit_logs IN SHARE ROW EXCLUSIVE MODE"))
        # Reflect only the columns that existed before ALTER, including on reruns.
        metadata = MetaData()
        snapshots = {}
        for model in (Employee, AuditLog):
            table = Table(model.__tablename__, metadata, autoload_with=conn)
            query = select(table).order_by(table.c.id)
            snapshots[table.name] = (query, conn.execute(query).all())

        conn.execute(text("""
            ALTER TABLE employees
                ADD COLUMN IF NOT EXISTS specializations VARCHAR NOT NULL DEFAULT '',
                ADD COLUMN IF NOT EXISTS daily_capacity_minutes INTEGER NOT NULL DEFAULT 480,
                ADD COLUMN IF NOT EXISTS current_workload_minutes INTEGER NOT NULL DEFAULT 0,
                ADD COLUMN IF NOT EXISTS is_available BOOLEAN NOT NULL DEFAULT TRUE
        """))
        for name, (query, before) in snapshots.items():
            if conn.execute(query).all() != before:
                raise RuntimeError(f"Unexpected change to {name}. Rolling back ALTER.")
            print(f"PASS {name}: {len(before)} rows, all pre-existing values unchanged")

    inspector = inspect(engine)
    for model in (Employee, Task):
        columns = [c["name"] for c in inspector.get_columns(model.__tablename__)]
        missing = set(model.__table__.columns.keys()) - set(columns)
        if missing:
            raise RuntimeError(f"Missing columns in {model.__tablename__}: {sorted(missing)}")
        print(f"PASS {model.__tablename__} ({len(columns)} columns): {', '.join(columns)}")


if __name__ == "__main__":
    main()
