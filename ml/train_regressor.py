"""Compare grouped effort regressors and export a raw-minute prediction pipeline."""

import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, median_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer
from xgboost import XGBRegressor

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data/durations.csv"
GROUPS = ROOT / "audit/duration_duplicate_groups.csv"
SPLIT = ROOT / "audit/duration_test_indices.json"
MODEL = ROOT / "models/duration_regressor.joblib"
FEATURES = ["title", "description"]
SEED = 42


def training_partition() -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """Verify both inputs, reserve zero-based CSV positions and return training rows only."""
    report = json.loads((ROOT / "reports/duration_cleaning_summary.json").read_text())
    hashes = report["output_sha256"]
    for path in (DATA, GROUPS):
        if hashlib.sha256(path.read_bytes()).hexdigest() != hashes[path.name]:
            raise ValueError(f"Unvalidated input: {path.name}")
    data = pd.read_csv(DATA, keep_default_na=False)
    mapping = pd.read_csv(GROUPS).set_index("task_id", verify_integrity=True)
    groups = mapping["group_id"].reindex(data["task_id"]).to_numpy()
    if pd.isna(groups).any() or len(mapping) != len(data) or not data.task_id.is_unique:
        raise ValueError("Incomplete or ambiguous task groups")
    splitter = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=SEED)
    train, test = next(splitter.split(data, groups=groups))
    if np.intersect1d(groups[train], groups[test]).size:
        raise RuntimeError("Group overlap in holdout")
    manifest = dict(dataset_sha256=hashes[DATA.name], groups_sha256=hashes[GROUPS.name],
                    random_state=SEED, train_count=len(train), test_count=len(test),
                    test_indices=test.tolist())
    if SPLIT.exists() and json.loads(SPLIT.read_text()) != manifest:
        raise ValueError("Refusing to replace a different reserved split")
    SPLIT.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Train {len(train)} | Reserved {len(test)} | Group overlap 0")
    rows = data.iloc[train]
    return rows[FEATURES], rows.duration_minutes.to_numpy(), groups[train]


def candidates() -> dict[str, Pipeline]:
    """Use importable functions so inference never depends on the training script."""
    text = Pipeline([
        ("combine", FunctionTransformer(pd.DataFrame.agg, kw_args={"func": " ".join, "axis": 1})),
        ("tfidf", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True,
                                  min_df=3, max_features=15000)),
    ])
    features = ColumnTransformer([("text", text, FEATURES)])
    models = {
        "Ridge": Ridge(alpha=1.0),
        "RandomForest": RandomForestRegressor(n_estimators=100, max_depth=20,
                                               random_state=SEED, n_jobs=-1),
        "XGBoost": XGBRegressor(n_estimators=200, max_depth=6, learning_rate=0.05,
                                subsample=0.8, colsample_bytree=0.8, random_state=SEED,
                                n_jobs=-1, tree_method="hist"),
    }
    return {name: Pipeline([
        ("features", clone(features)),
        ("minutes", TransformedTargetRegressor(regressor=model, func=np.log1p,
                                                inverse_func=np.expm1)),
    ]) for name, model in models.items()}


def compare(models: dict[str, Pipeline], x: pd.DataFrame, y: np.ndarray,
            groups: np.ndarray) -> str:
    """Fit vocabulary and P99 on each fold's training portion, score raw validation data."""
    scores = {name: [] for name in models}
    for fold, (fit, valid) in enumerate(GroupKFold(5).split(x, groups=groups), 1):
        cap = np.percentile(y[fit], 99)
        target = np.minimum(y[fit], cap)
        actual = y[valid]
        print(f"Fold {fold} | fit {len(fit)} | validation {len(valid)} | P99 {cap:.4f}")
        for name, pipeline in models.items():
            fitted = clone(pipeline).fit(x.iloc[fit], target)
            pred = fitted.predict(x.iloc[valid])
            scores[name].append([
                mean_absolute_error(actual, pred), median_absolute_error(actual, pred),
                root_mean_squared_error(actual, pred), r2_score(np.log1p(actual), np.log1p(pred)),
            ])
            print(f"  {name} MAE {scores[name][-1][0]:.6f}", flush=True)
    means = pd.DataFrame({k: np.mean(v, axis=0) for k, v in scores.items()},
                         index=["MAE (min)", "MedAE (min)", "RMSE (min)", "Log R2"]).T
    print("3-Model Comparison | Mean of five grouped folds")
    print(means.to_string(float_format="{:.8f}".format))
    return means["MAE (min)"].idxmin()


def main() -> None:
    """Refit the lowest-MAE candidate and verify round-trip predictions on training inputs."""
    x, y, groups = training_partition()
    models = candidates()
    winner = compare(models, x, y, groups)
    cap = np.percentile(y, 99)
    print(f"Winner {winner} | Training P99 {cap:.4f}")
    pipeline = models[winner].fit(x, np.minimum(y, cap))
    MODEL.parent.mkdir(exist_ok=True)
    joblib.dump(pipeline, MODEL)
    restored = joblib.load(MODEL)
    pred = restored.predict(x)
    if pred.dtype.kind != "f" or not np.isfinite(pred).all() or (pred <= 0).any():
        raise ValueError("Invalid training predictions after reload")
    np.testing.assert_allclose(pred[:5], pipeline.predict(x.iloc[:5]))
    print(f"Reload PASS | {len(pred)} positive float predictions | first three minutes {pred[:3]}")


if __name__ == "__main__":
    main()
