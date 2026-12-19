"""Evaluate the locked Module 1 classifier on its original Part 3 holdout."""

import hashlib
import json
from pathlib import Path

import joblib
import matplotlib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
from sklearn.svm import LinearSVC

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns


ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "models"
SPLIT_SHA256 = "5bf7a3bfed1a8c134622f437d167302ba19f34b683eda007713436468bafa490"
LABELS = ["Basic", "Moderate", "Critical"]
INPUTS = ["title", "description", "category"]


def load_holdout() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Verify the original index file and CSV before selecting zero-based positions."""
    raw = (ROOT / "audit" / "test_indices.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != SPLIT_SHA256:
        raise ValueError("The saved split differs from the one used in training.")
    split = json.loads(raw)
    path = ROOT / "data" / "tasks.csv"
    if hashlib.sha256(path.read_bytes()).hexdigest() != split["tasks_sha256"]:
        raise ValueError("The task dataset no longer matches the saved split.")
    tasks = pd.read_csv(path, keep_default_na=False)
    indices = split["test_indices"]
    if len(indices) != 974 or len(set(indices)) != 974 or any(
        type(index) is not int or not 0 <= index < len(tasks) for index in indices
    ):
        raise ValueError("Expected 974 distinct, valid row positions.")
    holdout = tasks.iloc[indices]
    if set(holdout["tier"]) != set(LABELS):
        raise ValueError("Unexpected holdout labels.")
    return tasks, holdout


def top_features(model: CalibratedClassifierCV) -> dict[str, list[dict]]:
    """Average signed SVC weights by class and feature, treating absent terms as zero."""
    weights = []
    for calibrated in model.calibrated_classifiers_:
        pipeline = calibrated.estimator
        svc = pipeline.named_steps["classifier"]
        if not isinstance(svc, LinearSVC):
            raise TypeError("Expected a calibrated LinearSVC pipeline.")
        names = pipeline.named_steps["features"].get_feature_names_out()
        weights.append(pd.DataFrame(svc.coef_.T, index=names, columns=svc.classes_))
    mean = pd.concat(weights).groupby(level=0).sum() / len(weights)
    result = {}
    for label in LABELS:
        result[label] = []
        for name, weight in mean[label].nlargest(10).items():
            field, _, term = name.partition("__")
            if field == "category":
                term = term.removeprefix("category_")
            result[label].append({"field": field, "term": term, "mean_coefficient": weight})
    return result


def save_heatmap(matrix: np.ndarray) -> None:
    """Display raw counts and row percentages in the same class order on both axes."""
    percentages = matrix / matrix.sum(axis=1, keepdims=True)
    annotations = np.array([
        [f"{count}\n{fraction:.1%}" for count, fraction in zip(row, fractions)]
        for row, fractions in zip(matrix, percentages)
    ])
    figure, axis = plt.subplots(figsize=(7.6, 6.3), layout="constrained")
    sns.heatmap(
        matrix, annot=annotations, fmt="", cmap="Blues", vmin=0, square=True,
        linewidths=1.5, linecolor="white", xticklabels=LABELS, yticklabels=LABELS,
        annot_kws={"fontsize": 14}, cbar_kws={"label": "Number of reports"}, ax=axis,
    )
    axis.set_title(f"FlowMind | Held-out confusion matrix\n{matrix.sum()} reports · Counts and row percentages",
                   fontsize=15, pad=18)
    axis.set_xlabel("Predicted tier", fontsize=12, labelpad=10)
    axis.set_ylabel("Actual tier", fontsize=12, labelpad=10)
    axis.tick_params(axis="both", labelrotation=0, labelsize=11)
    figure.savefig(MODELS / "confusion_matrix.png", dpi=350, facecolor="white")
    plt.close(figure)


def sanity_check(model: CalibratedClassifierCV, tasks: pd.DataFrame) -> None:
    """Check three illustrative Firefox tasks separately from the scored examples."""
    examples = pd.DataFrame([
        ("Typo in bookmark folder tooltip",
         "The tooltip has a spelling mistake. Creating and opening folders works normally.",
         "bookmarks & history"),
        ("PDF viewer loses the zoom level after switching tabs",
         "Open a PDF and zoom to 150%. Switch tabs and return. The view resets to 100%. "
         "Manually setting the zoom restores the view.", "pdf viewer"),
        ("Firefox crashes on startup after updating",
         "Every launch crashes before the first window opens. Restarting the computer "
         "does not help and users cannot access any websites.", "startup and profile system"),
    ], columns=INPUTS)
    if not examples.merge(tasks[INPUTS], on=INPUTS).empty:
        raise ValueError("A sanity example already exists in the dataset.")
    print("\nSanity checks (illustrative, excluded from metrics)")
    for expected, title, probabilities in zip(LABELS, examples["title"], model.predict_proba(examples)):
        best = probabilities.argmax()
        print(f"{title} | Expected {expected} | Predicted {model.classes_[best]} | "
              f"Confidence {probabilities[best]:.8%}")


def main() -> None:
    """Score the frozen pipeline once and export the three report artifacts."""
    tasks, test = load_holdout()
    print(f"Verified split and dataset hashes | {len(test)} held-out reports")
    model = joblib.load(MODELS / "task_classifier.joblib")
    if not isinstance(model, CalibratedClassifierCV) or set(model.classes_) != set(LABELS):
        raise TypeError("Expected the locked three-class calibrated classifier.")
    features = top_features(model)
    actual = test["tier"]
    predicted = model.predict(test[INPUTS])
    report = classification_report(actual, predicted, labels=LABELS, output_dict=True, zero_division=0)
    matrix = confusion_matrix(actual, predicted, labels=LABELS)
    metrics = {
        "test_size": len(test),
        "accuracy": accuracy_score(actual, predicted),
        "macro_f1": report["macro avg"]["f1-score"],
        "weighted_f1": report["weighted avg"]["f1-score"],
        "per_class": {label: report[label] for label in LABELS},
        "label_order": LABELS,
        "confusion_matrix": matrix.tolist(),
    }
    for filename, data in [("metrics.json", metrics), ("top_features.json", features)]:
        (MODELS / filename).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                                       encoding="utf-8")
    save_heatmap(matrix)
    print(json.dumps(metrics, indent=2))
    sanity_check(model, tasks)


if __name__ == "__main__":
    main()
