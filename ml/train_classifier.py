"""Compare three classifiers on the saved training partition and export the winner."""

import hashlib
import json
import logging
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from numpy.typing import NDArray
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from sklearn.base import BaseEstimator
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.svm import LinearSVC
from threadpoolctl import threadpool_limits


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "tasks.csv"
MODEL = ROOT / "models" / "task_classifier.joblib"
HOLDOUT = ROOT / "audit" / "test_indices.json"
SEED = 42
FOLDS = 5
FEATURES = ["title", "description", "category"]
LOG = logging.getLogger("flowmind")
Indices = NDArray[np.integer]
MODELS = ("Random Forest", "Logistic Regression", "Calibrated LinearSVC")


def load_groups(tasks: pd.DataFrame) -> Indices:
    """Join Bugzilla IDs to CSV positions and connect every chain of similar tasks."""
    mapping = pd.read_csv(ROOT / "audit" / "source_mapping.csv").sort_values("csv_row")
    pairs = pd.read_csv(ROOT / "audit" / "near_duplicates.csv")
    expected_rows = np.arange(2, len(tasks) + 2)
    if not np.array_equal(mapping["csv_row"], expected_rows):
        raise ValueError("Source mapping must cover every CSV record exactly once.")
    if mapping["bug_id"].isna().any() or not mapping["bug_id"].is_unique:
        raise ValueError("Source mapping contains missing or duplicate Bugzilla IDs.")
    if not np.array_equal(mapping["tier"], tasks["tier"]):
        raise ValueError("Mapped tiers do not match the order of tasks.csv.")

    bug_ids = pd.Index(mapping["bug_id"])
    left = bug_ids.get_indexer(pairs["bug_id_a"])
    right = bug_ids.get_indexer(pairs["bug_id_b"])
    if (left < 0).any() or (right < 0).any():
        raise ValueError("A near-duplicate pair refers to an unknown Bugzilla ID.")
    graph = coo_matrix((np.ones(len(pairs)), (left, right)), shape=(len(tasks), len(tasks)))
    count, groups = connected_components(graph, directed=False)
    LOG.info("Grouped %d near-duplicate pairs into %d total groups including singletons.",
             len(pairs), count)
    return groups


def grouped_folds(labels: pd.Series, groups: Indices) -> list[tuple[Indices, Indices]]:
    """Make reproducible folds and reject group overlap or missing classes."""
    splitter = StratifiedGroupKFold(n_splits=FOLDS, shuffle=True, random_state=SEED)
    splits = list(splitter.split(labels, labels, groups))
    for train, validation in splits:
        if np.intersect1d(groups[train], groups[validation]).size:
            raise ValueError("A near-duplicate group crosses a split boundary.")
        if labels.iloc[validation].nunique() != labels.nunique():
            raise ValueError("A validation fold is missing a class.")
    return splits


def build_pipeline(classifier: BaseEstimator) -> Pipeline:
    """Learn separate title and description vocabularies inside each training fold."""
    features = ColumnTransformer([
        ("title", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True), "title"),
        ("description", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True), "description"),
        ("category", OneHotEncoder(handle_unknown="ignore"), ["category"]),
    ])
    return Pipeline([("features", features), ("classifier", classifier)])


def build_model(name: str, labels: pd.Series, groups: Indices) -> BaseEstimator:
    """Keep preprocessing inside calibration folds and refit the SVC on all available rows."""
    if name == "Random Forest":
        return build_pipeline(RandomForestClassifier(n_estimators=150, random_state=SEED, n_jobs=-1))
    if name == "Logistic Regression":
        return build_pipeline(LogisticRegression(max_iter=1000, C=1.0))
    if name == "Calibrated LinearSVC":
        return CalibratedClassifierCV(
            build_pipeline(LinearSVC(random_state=SEED)),
            cv=grouped_folds(labels, groups),
            ensemble=False,
        )
    raise ValueError(f"Unknown model: {name}")


def compare_models(inputs: pd.DataFrame, labels: pd.Series, groups: Indices) -> str:
    """Reuse outer folds and rank by mean macro F1, breaking ties with weighted F1."""
    folds = grouped_folds(labels, groups)
    means = {}
    for name in MODELS:
        scores = []
        for number, (train, valid) in enumerate(folds, start=1):
            model = build_model(name, labels.iloc[train], groups[train])
            model.fit(inputs.iloc[train], labels.iloc[train])
            predictions = model.predict(inputs.iloc[valid])
            actual = labels.iloc[valid]
            macro = f1_score(actual, predictions, average="macro")
            weighted = f1_score(actual, predictions, average="weighted")
            scores.append((macro, weighted))
            LOG.info("%-21s | Fold %d | Macro %.8f | Weighted %.8f", name, number, macro, weighted)
        means[name] = tuple(np.mean(scores, axis=0))

    LOG.info("Model comparison | Mean across %d grouped folds", FOLDS)
    LOG.info("%-21s | %12s | %12s", "Model", "Macro F1", "Weighted F1")
    for name, (macro, weighted) in means.items():
        LOG.info("%-21s | %12.8f | %12.8f", name, macro, weighted)
    return max(means, key=means.get)


def main() -> None:
    """Use the persisted holdout as an exclusion list for model selection and fitting."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    LOG.info("[1/4] Checking dataset identity and near-duplicate groups")
    digest = hashlib.sha256(DATA.read_bytes()).hexdigest()
    summary = json.loads((ROOT / "reports" / "data_cleaning_summary.json").read_text(encoding="utf-8"))
    if digest != summary["tasks_sha256"]:
        raise ValueError("Dataset differs from the preparation report. Verify the audit files.")
    tasks = pd.read_csv(DATA, keep_default_na=False)
    groups = load_groups(tasks)
    LOG.info("[2/4] Checking the saved Part 3 split")
    split = json.loads(HOLDOUT.read_text(encoding="utf-8"))
    if split["tasks_sha256"] != digest or split["random_state"] != SEED:
        raise ValueError("Holdout metadata does not match this dataset and seed.")
    test = np.asarray(split["test_indices"])
    if (test.ndim != 1 or test.dtype.kind not in "iu" or len(test) != 974
            or len(np.unique(test)) != len(test) or test.min() < 0 or test.max() >= len(tasks)):
        raise ValueError("Expected 974 unique, valid Part 3 indices.")
    train = np.setdiff1d(np.arange(len(tasks)), test)
    if np.intersect1d(groups[train], groups[test]).size:
        raise ValueError("A near-duplicate group overlaps the holdout.")
    LOG.info("Training: %d | Held out: %d | Shared groups: 0", len(train), len(test))
    inputs = tasks.iloc[train][FEATURES]
    labels = tasks.iloc[train]["tier"]
    LOG.info("[3/4] Comparing models on the same five training folds")
    with threadpool_limits(limits=1, user_api="blas"):
        winner = compare_models(inputs, labels, groups[train])
        LOG.info("[4/4] Fitting %s on all %d training rows", winner, len(train))
        model = build_model(winner, labels, groups[train])
        model.fit(inputs, labels)
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    temporary = MODEL.with_suffix(".joblib.tmp")
    joblib.dump(model, temporary, compress=3)
    temporary.replace(MODEL)
    LOG.info("Saved %s", MODEL)


if __name__ == "__main__":
    main()
