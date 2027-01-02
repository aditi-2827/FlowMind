"""Create the automation delivery log without writing to any existing business table."""
import hashlib
import sys
from pathlib import Path

from sqlalchemy import CheckConstraint, inspect
from sqlalchemy.schema import AddConstraint

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.database import engine
from backend.app.models import WebhookDelivery


TABLES = ("employees", "tasks", "audit_logs", "spaces", "sprints", "task_comments")


def snapshot(conn):
    result = {}
    for name in TABLES:
        digest = hashlib.sha256()
        count = 0
        for row, in conn.exec_driver_sql(f"SELECT to_jsonb(t)::text FROM {name} t ORDER BY id"):
            digest.update(row.encode() + b"\n")
            count += 1
        result[name] = count, digest.digest()
    return result


def main():
    if engine.dialect.name != "postgresql":
        raise RuntimeError("PostgreSQL required")
    table = WebhookDelivery.__table__
    with engine.begin() as conn:
        conn.exec_driver_sql("SET LOCAL lock_timeout = '10s'")
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        conn.exec_driver_sql("LOCK TABLE " + ", ".join(TABLES) + " IN SHARE MODE")
        before = snapshot(conn)
        existed = inspect(conn).has_table(table.name)
        table.create(conn, checkfirst=True)
        # A previous, partial installation may have the table but lack indexes or constraints.
        for index in table.indexes:
            index.create(conn, checkfirst=True)
        schema = inspect(conn)
        checks = {c["name"] for c in schema.get_check_constraints(table.name)}
        for constraint in table.constraints:
            if isinstance(constraint, CheckConstraint) and constraint.name not in checks:
                conn.execute(AddConstraint(constraint))
        if not schema.get_pk_constraint(table.name)["constrained_columns"]:
            conn.execute(AddConstraint(table.primary_key))
        if not any(fk["constrained_columns"] == ["task_id"] and fk["referred_table"] == "tasks"
                   and fk["referred_columns"] == ["id"] and fk["options"].get("ondelete") == "SET NULL"
                   for fk in schema.get_foreign_keys(table.name)):
            conn.execute(AddConstraint(next(iter(table.foreign_key_constraints))))
        if before != snapshot(conn):
            raise RuntimeError("Business data changed during migration; rolling back")
    print("webhook_deliveries:", "already present" if existed else "created")
    print("Unchanged counts and SHA-256:", {k: v[0] for k, v in before.items()})


if __name__ == "__main__":
    main()
