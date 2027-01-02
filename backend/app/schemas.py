from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints


Tier = Literal["Basic", "Moderate", "Critical"]
TaskText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Probability = Annotated[float, Field(ge=0.0, le=1.0)]


class TaskClassifyRequest(BaseModel):
    title: TaskText = Field(max_length=200)
    description: TaskText = Field(max_length=4000)
    category: TaskText = Field(max_length=64)


class TaskClassifyResponse(BaseModel):
    predicted_tier: Tier
    confidence: Probability
    probabilities: dict[Tier, Probability] = Field(min_length=3, max_length=3)


class TaskDurationRequest(BaseModel):
    title: TaskText = Field(max_length=200)
    description: TaskText = Field(max_length=4000)


class TaskDurationResponse(BaseModel):
    estimated_minutes: float = Field(gt=0, allow_inf_nan=False)
    estimated_hours: float = Field(ge=0, allow_inf_nan=False)
    formatted_duration: str
    suggested_deadline_utc: AwareDatetime


WorkType = Literal["task", "bug", "feature", "incident"]


class TaskCreateAssignRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=4000)
    category: str = Field("", max_length=64)
    work_type: WorkType = "task"
    space_id: int | None = None
    sprint_id: int | None = None


class AssignedEmployeeSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str
    skill_tier: str
    current_workload_minutes: float
    daily_capacity_minutes: int


DeliveryStatus = Literal["delivered", "failed", "skipped"]


class DeliveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: str
    task_id: int | None
    event_type: str
    target_url: str
    status: DeliveryStatus
    http_status: int | None
    attempts: int
    latency_ms: int | None
    error_message: str | None
    created_at: datetime


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    category: str
    predicted_tier: str
    space_id: int | None
    sprint_id: int | None
    work_type: WorkType
    is_blocked: bool
    blocker_reason: str | None
    comment_count: int
    classification_confidence: float
    estimated_minutes: float
    suggested_deadline_utc: datetime
    status: str
    assigned_employee: Optional[AssignedEmployeeSummary] = None
    reviewer_id: Optional[int] = None
    reviewer: Optional[AssignedEmployeeSummary] = None
    assignment_reason: str
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    actual_minutes: float | None = None
    n8n_triggered: bool = False
    n8n_last_event: str | None = None
    n8n_last_status: DeliveryStatus | None = None


class AvailableTask(TaskOut):
    domain_match: bool
    has_capacity: bool


class TaskCreateAssignResponse(TaskOut):
    pass


class EmployeeOut(AssignedEmployeeSummary):
    specializations: str
    is_available: bool


class UserProfile(EmployeeOut):
    role: Literal["admin", "employee"]


class TaskStatusUpdate(BaseModel):
    status: str = Field(description="assigned, in_progress, in_review or completed")
    note: TaskText | None = Field(None, max_length=1000)


class TaskCounts(BaseModel):
    backlog: int
    in_review: int
    blocked_active: int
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
    current_workload_minutes: float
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


class BacklogOut(TaskOut):
    confidence_score: float


class BlockerUpdate(BaseModel):
    is_blocked: bool
    blocker_reason: str | None = Field(None, max_length=500)


class SprintMove(BaseModel):
    sprint_id: int | None


class Reassignment(BaseModel):
    employee_id: int
    reason: TaskText = Field(max_length=500)


class Availability(BaseModel):
    is_available: bool


class CommentCreate(BaseModel):
    body: TaskText = Field(max_length=2000)


class CommentOut(BaseModel):
    body: str
    id: int
    task_id: int
    author_id: int
    author_username: str
    author_full_name: str
    author_role: str
    created_at: AwareDatetime


class ActivityOut(BaseModel):
    id: int
    event_type: str
    actor: str
    details: str
    timestamp: AwareDatetime


class SpaceOut(BaseModel):
    id: int
    key: str
    name: str
    description: str
    default_categories: str
    backlog_count: int
    active_count: int
    in_review_count: int
    blocked_count: int


class SprintFields(BaseModel):
    name: str
    goal: str | None = None
    space_id: int | None = None
    start_date: datetime | None = None
    end_date: datetime | None = None


class SprintCreate(SprintFields):
    name: TaskText = Field(max_length=120)
    goal: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


class SprintCounts(BaseModel):
    total: int
    backlog: int
    unassigned: int
    assigned: int
    in_progress: int
    in_review: int
    completed: int
    blocked: int


class SprintOut(SprintFields):
    id: int
    status: Literal["planned", "active", "completed"]
    created_at: AwareDatetime
    completed_at: AwareDatetime | None
    task_counts: SprintCounts
    total_estimated_minutes: float


class SprintStarted(BaseModel):
    sprint: SprintOut
    assigned_count: int
    escalated_count: int
    tasks: list[TaskCreateAssignResponse]


class SprintCompleted(BaseModel):
    sprint: SprintOut
    completed_count: int
    rolled_over_count: int


class Notification(BaseModel):
    id: str
    kind: str
    severity: str
    task_id: int
    title: str
    message: str
    created_at: AwareDatetime


class Inbox(BaseModel):
    count: int
    items: list[Notification]
