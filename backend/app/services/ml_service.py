"""Run the saved Module 1 pipeline once per request, loading it once per worker."""

import logging
from pathlib import Path
from threading import Lock
from typing import get_args

import joblib
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV

from ..schemas import TaskClassifyResponse, Tier


MODEL_PATH = Path(__file__).resolve().parents[3] / "ml" / "models" / "task_classifier.joblib"
_load_lock = Lock()
_model: CalibratedClassifierCV | None = None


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
