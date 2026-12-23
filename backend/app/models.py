from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Integer, String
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

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    event_type = Column(String, nullable=False)
    actor = Column(String, nullable=False)
    details = Column(String, nullable=False)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))