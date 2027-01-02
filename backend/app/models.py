from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, Numeric, ForeignKey, Integer, String, Text, Index, CheckConstraint, func, select
from sqlalchemy.orm import relationship, column_property
from .database import Base

class Employee(Base):
    __tablename__ = "employees"
    __table_args__ = (
        CheckConstraint("current_workload_minutes >= 0", name="ck_employee_workload_min"),
        CheckConstraint("current_workload_minutes <= daily_capacity_minutes", name="ck_employee_capacity"),
        CheckConstraint("role IN ('admin', 'employee')", name="ck_employee_role"),
    )

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    full_name = Column(String, nullable=False)
    role = Column(String, default="employee", nullable=False)  # "employee" or "admin"
    skill_tier = Column(String, default="intermediate", nullable=False)
    daily_cognitive_load = Column(Integer, default=0)
    hashed_password = Column(String, nullable=False)
    specializations = Column(String, default="", nullable=False)
    daily_capacity_minutes = Column(Integer, default=480, nullable=False)
    current_workload_minutes = Column(Numeric(10, 2), default=0, nullable=False)
    is_available = Column(Boolean, default=True, nullable=False)

def utc_now():
    return datetime.now(timezone.utc)


class Space(Base):
    __tablename__ = "spaces"
    __table_args__ = (CheckConstraint("key = upper(key)"),)

    id = Column(Integer, primary_key=True)
    key = Column(String, unique=True, nullable=False)
    name = Column(String, nullable=False)
    description = Column(Text, default="", nullable=False)
    default_categories = Column(String, default="", nullable=False)


class Sprint(Base):
    __tablename__ = "sprints"

    id = Column(Integer, primary_key=True)
    space_id = Column(Integer, ForeignKey("spaces.id"), index=True)
    name = Column(String, nullable=False)
    goal = Column(Text)
    status = Column(String, default="planned", nullable=False)
    start_date = Column(DateTime(timezone=True))
    end_date = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    completed_at = Column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("status IN ('planned','active','completed')"),
        Index("one_active_sprint", status, unique=True,
              postgresql_where=status == "active", sqlite_where=status == "active"),
    )


class TaskComment(Base):
    __tablename__ = "task_comments"

    id = Column(Integer, primary_key=True)
    task_id = Column(Integer, ForeignKey("tasks.id"), nullable=False, index=True)
    author_id = Column(Integer, ForeignKey("employees.id"), index=True, nullable=False)
    body = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    author = relationship("Employee")


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint("estimated_minutes IS NULL OR estimated_minutes > 0", name="ck_task_estimate"),
        CheckConstraint("actual_minutes IS NULL OR actual_minutes >= 0", name="ck_task_actual"),
        CheckConstraint("status IN ('backlog','unassigned','assigned','in_progress','in_review','completed')",
                        name="ck_task_status"),
        CheckConstraint("work_type IN ('task','bug','feature','incident')", name="ck_task_type"),
        CheckConstraint("reviewer_id IS NULL OR assigned_employee_id IS NULL OR reviewer_id <> assigned_employee_id",
                        name="ck_tasks_reviewer_not_assignee"),
    )

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, nullable=False)
    description = Column(String, nullable=False)
    category = Column(String, default="", nullable=False)
    predicted_tier = Column(String, nullable=False)
    classification_confidence = Column(Float, nullable=False)
    estimated_minutes = Column(Float, nullable=False)
    suggested_deadline_utc = Column(DateTime(timezone=True), nullable=False)
    status = Column(String, default="assigned", nullable=False)
    assigned_employee_id = Column(Integer, ForeignKey("employees.id"), index=True, nullable=True)
    reviewer_id = Column(Integer, ForeignKey("employees.id"), nullable=True, index=True)
    assignment_reason = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    actual_minutes = Column(Float, nullable=True)

    space_id = Column(Integer, ForeignKey("spaces.id"), index=True)
    sprint_id = Column(Integer, ForeignKey("sprints.id"), index=True)
    work_type = Column(String, default="task", server_default="task", nullable=False)
    is_blocked = Column(Boolean, default=False, server_default="false", nullable=False)
    blocker_reason = Column(Text)
    comment_count = column_property(
        select(func.count(TaskComment.id)).where(TaskComment.task_id == id)
        .correlate_except(TaskComment).scalar_subquery()
    )

    space = relationship("Space")
    sprint = relationship("Sprint")
    assigned_employee = relationship("Employee", foreign_keys=[assigned_employee_id])
    reviewer = relationship("Employee", foreign_keys=[reviewer_id])


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        CheckConstraint("status IN ('delivered', 'failed', 'skipped')", name="ck_webhook_delivery_status"),
        CheckConstraint("attempts >= 1", name="ck_webhook_delivery_attempts"),
    )

    id = Column(Integer, primary_key=True)
    event_id = Column(String(36), nullable=False, index=True)
    task_id = Column(Integer, ForeignKey("tasks.id", ondelete="SET NULL"), index=True)
    event_type = Column(String(64), nullable=False, index=True)
    target_url = Column(String(512), nullable=False)
    status = Column(String(20), nullable=False)
    http_status = Column(Integer)
    attempts = Column(Integer, nullable=False, default=1, server_default="1")
    latency_ms = Column(Integer)
    error_message = Column(String(500))
    created_at = Column(DateTime(timezone=True), default=utc_now, server_default=func.now(),
                        nullable=False, index=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    event_type = Column(String, nullable=False)
    actor = Column(String, nullable=False)
    details = Column(String, nullable=False)
    timestamp = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
