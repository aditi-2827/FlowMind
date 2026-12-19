"""Load each task prediction pipeline lazily, once per worker."""

import logging
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from typing import get_args

import joblib
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV

from sklearn.pipeline import Pipeline

from ..schemas import TaskClassifyResponse, TaskDurationResponse, Tier


MODEL_PATH = Path(__file__).resolve().parents[3] / "ml" / "models" / "task_classifier.joblib"
_load_lock = Lock()
_model: CalibratedClassifierCV | None = None
DURATION_PATH = MODEL_PATH.with_name("duration_regressor.joblib")
_duration_lock = Lock()
_duration_model: Pipeline | None = None


class DurationUnavailable(RuntimeError):
    """The duration pipeline cannot provide a usable estimate."""


def _get_duration_model() -> Pipeline:
    global _duration_model
    with _duration_lock:
        if _duration_model is None:
            try:
                model = joblib.load(DURATION_PATH)
                if list(model.feature_names_in_) != ["title", "description"]:
                    raise ValueError("Unexpected duration model inputs")
            except Exception as error:
                logging.getLogger(__name__).exception("Failed to load duration model")
                raise DurationUnavailable("Duration estimator unavailable") from error
            _duration_model = model
        return _duration_model


def estimate_task_duration(title: str, description: str) -> TaskDurationResponse:
    """Estimate effort in minutes and suggest a deadline assuming an immediate start."""
    inputs = pd.DataFrame([{"title": title.strip(), "description": description.strip()}])
    minutes = round(float(_get_duration_model().predict(inputs)[0]), 2)
    if not math.isfinite(minutes) or minutes <= 0:
        raise DurationUnavailable("Invalid duration estimate")
    hours, remainder = divmod(round(minutes), 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if remainder:
        parts.append(f"{remainder} minute{'s' if remainder != 1 else ''}")
    return TaskDurationResponse(
        estimated_minutes=minutes,
        estimated_hours=round(minutes / 60, 2),
        formatted_duration=" ".join(parts) or "less than 1 minute",
        suggested_deadline_utc=datetime.now(timezone.utc) + timedelta(minutes=minutes),
    )


class ClassifierUnavailable(RuntimeError):
    """The saved classifier could not be loaded for inference."""


def _get_model() -> CalibratedClassifierCV:
    global _model
    with _load_lock:
        if _model is None:
            try:
                model = joblib.load(MODEL_PATH)
                if set(model.classes_) != set(get_args(Tier)):
                    raise ValueError("Unexpected task classifier labels")
            except Exception as error:
                logging.getLogger(__name__).exception("Failed to load the task classifier")
                raise ClassifierUnavailable("Task classifier unavailable") from error
            _model = model
        return _model


def classify_task(title: str, description: str, category: str) -> TaskClassifyResponse:
    """Use the same category normalisation and feature names as the training dataset."""
    model = _get_model()
    inputs = pd.DataFrame([{
        "title": title.strip(),
        "description": description.strip(),
        "category": " ".join(category.casefold().split()),
    }])
    scores = model.predict_proba(inputs)[0]
    probabilities = {str(label): float(score) for label, score in zip(model.classes_, scores)}
    predicted = str(model.classes_[scores.argmax()])
    return TaskClassifyResponse(
        predicted_tier=predicted,
        confidence=probabilities[predicted],
        probabilities=probabilities,
    )
