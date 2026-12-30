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


class TaskCreateAssignResponse(TaskOut):
    n8n_triggered: bool = False


class EmployeeOut(AssignedEmployeeSummary):
    specializations: str
    is_available: bool


class TaskStatusUpdate(BaseModel):
    status: str = Field(description="assigned, in_progress or completed")
