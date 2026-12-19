import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..auth import get_current_employee
from ..database import get_db
from ..models import AuditLog, Employee
from ..schemas import TaskClassifyRequest, TaskClassifyResponse, TaskDurationRequest, TaskDurationResponse
from ..services.ml_service import (
    ClassifierUnavailable, DurationUnavailable, classify_task, estimate_task_duration,
)


router = APIRouter(prefix="/tasks", tags=["Tasks"])


@router.post("/classify", response_model=TaskClassifyResponse)
def classify(
    payload: TaskClassifyRequest,
    employee: Employee = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> TaskClassifyResponse:
    """Predict the task tier and record the authenticated employee's classification."""
    try:
        result = classify_task(payload.title, payload.description, payload.category)
    except ClassifierUnavailable as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error

    details = {
        "employee_id": employee.id,
        "title": payload.title,
        "predicted_tier": result.predicted_tier,
        "confidence": result.confidence,
    }
    db.add(AuditLog(event_type="TASK_CLASSIFIED", actor=employee.username, details=json.dumps(details)))
    db.commit()
    return result


@router.post("/estimate-duration", response_model=TaskDurationResponse)
def estimate_duration(
    payload: TaskDurationRequest,
    employee: Employee = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> TaskDurationResponse:
    """Suggest a UTC deadline based on effort alone, without scheduling the task."""
    try:
        result = estimate_task_duration(payload.title, payload.description)
    except DurationUnavailable as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error

    details = {
        "employee_id": employee.id,
        "title": payload.title,
        **result.model_dump(mode="json", include={"estimated_minutes", "suggested_deadline_utc"}),
    }
    db.add(AuditLog(event_type="TASK_DURATION_ESTIMATED", actor=employee.username,
                    details=json.dumps(details)))
    db.commit()
    return result
