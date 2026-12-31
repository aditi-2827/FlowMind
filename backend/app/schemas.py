from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints


Tier = Literal["Basic", "Moderate", "Critical"]
TaskText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Probability = Annotated[float, Field(ge=0.0, le=1.0)]


class TaskClassifyRequest(BaseModel):
    title: TaskText
    description: TaskText
    category: TaskText


class TaskClassifyResponse(BaseModel):
    predicted_tier: Tier
    confidence: Probability
    probabilities: dict[Tier, Probability] = Field(min_length=3, max_length=3)


class TaskDurationRequest(BaseModel):
    title: TaskText
    description: TaskText


class TaskDurationResponse(BaseModel):
    estimated_minutes: float = Field(gt=0, allow_inf_nan=False)
    estimated_hours: float = Field(ge=0, allow_inf_nan=False)
    formatted_duration: str
    suggested_deadline_utc: AwareDatetime


class TaskCreateAssignRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=3)
    description: str = Field(min_length=5)
    category: str = ""


class AssignedEmployeeSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str
    skill_tier: str
    current_workload_minutes: int
    daily_capacity_minutes: int


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    category: str
    predicted_tier: str
    classification_confidence: float
    estimated_minutes: float
    suggested_deadline_utc: datetime
    status: str
    assigned_employee: Optional[AssignedEmployeeSummary] = None
    assignment_reason: str
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    actual_minutes: float | None = None


class TaskCreateAssignResponse(TaskOut):
    n8n_triggered: bool = False


class EmployeeOut(AssignedEmployeeSummary):
    specializations: str
    is_available: bool


class UserProfile(EmployeeOut):
    role: Literal["admin", "employee"]


class TaskStatusUpdate(BaseModel):
    status: str = Field(description="assigned, in_progress or completed")


class TaskCounts(BaseModel):
    total: int
    assigned: int
    in_progress: int
    completed: int
    unassigned: int
    overdue_active: int


class DeliveryMetrics(BaseModel):
    on_time_completed: int
    late_completed: int
    on_time_rate_pct: float | None
    avg_confidence_pct: float | None


class DurationComparison(BaseModel):
    task_id: int
    title: str
    predicted_tier: str
    estimated_minutes: float
    actual_minutes: float
    on_time: bool
    completed_at: AwareDatetime


class DurationAccuracy(BaseModel):
    avg_estimated_minutes: float | None
    avg_actual_minutes: float | None
    mae_minutes: float | None
    predicted_vs_actual: list[DurationComparison]


class TierCount(BaseModel):
    tier: str
    count: int


class WorkloadSummary(BaseModel):
    avg_utilization_pct: float | None
    available_employees: int
    unavailable_employees: int
    near_capacity_employees: int


class EmployeeAnalytics(BaseModel):
    employee_id: int
    username: str
    full_name: str
    skill_tier: str
    is_available: bool
    current_workload_minutes: int
    daily_capacity_minutes: int
    utilization_pct: float
    assigned_count: int
    completed_count: int
    overdue_active_count: int
    on_time_completed: int
    late_completed: int
    on_time_rate_pct: float | None
    avg_estimated_minutes: float | None
    avg_actual_minutes: float | None


class AnalyticsResponse(BaseModel):
    per_employee: list[EmployeeAnalytics]
    task_counts: TaskCounts
    delivery_metrics: DeliveryMetrics
    duration_accuracy: DurationAccuracy
    tier_distribution: list[TierCount]
    workload_summary: WorkloadSummary
