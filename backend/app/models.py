from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, Index, CheckConstraint, func, select
from sqlalchemy.orm import relationship, column_property
from .database import Base

class Employee(Base):
    __tablename__ = "employees"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    full_name = Column(String, nullable=False)
    role = Column(String, default="employee")  # "employee" or "admin"
    skill_tier = Column(String, default="intermediate")
    daily_cognitive_load = Column(Integer, default=0)
    hashed_password = Column(String, nullable=False)
    specializations = Column(String, default="", nullable=False)
    daily_capacity_minutes = Column(Integer, default=480, nullable=False)
    current_workload_minutes = Column(Integer, default=0, nullable=False)
    is_available = Column(Boolean, default=True, nullable=False)

def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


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
    space_id = Column(Integer, ForeignKey("spaces.id"))
    name = Column(String, nullable=False)
    goal = Column(Text)
    status = Column(String, default="planned", nullable=False)
    start_date = Column(DateTime)
    end_date = Column(DateTime)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    completed_at = Column(DateTime)
    __table_args__ = (
        CheckConstraint("status IN ('planned','active','completed')"),
        Index("one_active_sprint", status, unique=True,
              postgresql_where=status == "active", sqlite_where=status == "active"),
    )


class TaskComment(Base):
    __tablename__ = "task_comments"

    id = Column(Integer, primary_key=True)
    task_id = Column(Integer, ForeignKey("tasks.id"), nullable=False, index=True)
    author_id = Column(Integer, ForeignKey("employees.id"), nullable=False)
    body = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    author = relationship("Employee")


class Task(Base):
    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, nullable=False)
    description = Column(String, nullable=False)
    category = Column(String, default="", nullable=False)
    predicted_tier = Column(String, nullable=False)
    classification_confidence = Column(Float, nullable=False)
    estimated_minutes = Column(Float, nullable=False)
    suggested_deadline_utc = Column(DateTime, nullable=False)
    status = Column(String, default="assigned", nullable=False)
    assigned_employee_id = Column(Integer, ForeignKey("employees.id"), nullable=True)
    assignment_reason = Column(String, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    actual_minutes = Column(Float, nullable=True)

    space_id = Column(Integer, ForeignKey("spaces.id"))
    sprint_id = Column(Integer, ForeignKey("sprints.id"))
    work_type = Column(String, default="task", server_default="task", nullable=False)
    is_blocked = Column(Boolean, default=False, server_default="false", nullable=False)
    blocker_reason = Column(Text)
    comment_count = column_property(
        select(func.count(TaskComment.id)).where(TaskComment.task_id == id)
        .correlate_except(TaskComment).scalar_subquery()
    )

    assigned_employee = relationship("Employee")

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    event_type = Column(String, nullable=False)
    actor = Column(String, nullable=False)
    details = Column(String, nullable=False)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
