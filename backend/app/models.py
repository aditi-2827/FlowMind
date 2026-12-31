from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import relationship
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

    assigned_employee = relationship("Employee")

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    event_type = Column(String, nullable=False)
    actor = Column(String, nullable=False)
    details = Column(String, nullable=False)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
