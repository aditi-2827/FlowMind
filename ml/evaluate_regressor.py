"""Evaluate the locked Ridge pipeline against uncapped JOSSE effort records."""
import hashlib
import json
from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, median_absolute_error, root_mean_squared_error, r2_score
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import Pipeline

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "models"
AUDIT = ROOT / "audit"
FIELDS = ["title", "description"]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_split() -> tuple[pd.DataFrame, float]:
    """Verify the original CSVs and independently reproduce the saved group split."""
    split = json.loads((AUDIT / "duration_test_indices.json").read_text())
    hashes = json.loads((ROOT / "reports/duration_cleaning_summary.json").read_text())["output_sha256"]
    data = ROOT / "data/durations.csv"
    mapping = AUDIT / "duration_source_mapping.csv"
    groups = AUDIT / "duration_duplicate_groups.csv"
    for path in (data, mapping, groups):
        if digest(path) != hashes[path.name]:
            raise ValueError(f"Cleaning manifest mismatch: {path.name}")
    if (hashes[data.name] != split["dataset_sha256"] or
            hashes[groups.name] != split["groups_sha256"]):
        raise ValueError("Training manifest mismatch")
    df = pd.read_csv(data, keep_default_na=False).set_index("task_id", verify_integrity=True)
    group = pd.read_csv(groups).set_index("task_id", verify_integrity=True).loc[df.index, "group_id"]
    train, test = next(GroupShuffleSplit(n_splits=1, test_size=.2, random_state=42)
                       .split(df, groups=group))
    if (test.tolist() != split["test_indices"] or len(test) != 3907 or
            len(train) != split["train_count"] or len(test) != split["test_count"] or
            np.intersect1d(group.iloc[train], group.iloc[test]).size):
        raise ValueError("Unexpected test indices, counts or group overlap")
    held = df.iloc[split["test_indices"]].copy()
    audit = pd.read_csv(mapping).set_index("task_id", verify_integrity=True).loc[held.index]
    if not np.allclose(audit["Logged seconds"] / 60, held.duration_minutes, atol=1e-8, rtol=0):
        raise ValueError("Source mapping does not match actual minutes")
    held["estimate"] = pd.to_numeric(audit["Estimate minutes"], errors="coerce")
    print("PASS: hashes, reserved indices, zero group overlap and source mapping")
    return held, float(df.iloc[train].duration_minutes.median())


def errors(actual: np.ndarray, pred: np.ndarray) -> dict:
    """Compute errors on the original minute scale."""
    return {"MAE": float(mean_absolute_error(actual, pred)),
            "MedAE": float(median_absolute_error(actual, pred)),
            "RMSE": float(root_mean_squared_error(actual, pred))}


def plot(actual: np.ndarray, pred: np.ndarray) -> None:
    """Keep the entire tail visible with identical logarithmic axes."""
    fig, ax = plt.subplots(figsize=(7, 7), layout="constrained")
    limits = [min(actual.min(), pred.min()) * .8, max(actual.max(), pred.max()) * 1.25]
    ax.set(xscale="log", yscale="log", xlim=limits, ylim=limits,
           xlabel="Actual logged effort (minutes)", ylabel="Predicted effort (minutes)")
    ax.set_aspect("equal")
    ax.set_title(f"FlowMind Ridge • {len(actual):,} held-out tasks", pad=14, weight="bold")
    ax.grid(alpha=.2)
    ax.set_axisbelow(True)
    ax.scatter(actual, pred, s=13, color="#147990", alpha=.32, edgecolors="none")
    ax.plot(limits, limits, "--", color="#bf5427", label="Ideal prediction (y = x)")
    ax.legend(loc="upper left")
    fig.savefig(OUT / "duration_actual_vs_predicted.png", dpi=350)
    plt.close(fig)


def features(model: Pipeline) -> dict:
    """Rank signed weights in the fitted log1p(minutes) model."""
    terms = model["features"].named_transformers_["text"]["tfidf"].get_feature_names_out()
    ridge = model["minutes"].regressor_
    if not isinstance(ridge, Ridge) or ridge.coef_.shape != terms.shape:
        raise ValueError("Unexpected Ridge feature mapping")
    order = np.argsort(ridge.coef_)
    return {label: [{"term": str(terms[i]), "coefficient": float(ridge.coef_[i])} for i in indices]
            for label, indices in (("longest", order[::-1][:10]), ("shortest", order[:10]))}


def sanity(model: Pipeline, held: pd.DataFrame) -> None:
    """Demonstrate inference on three newly written examples."""
    examples = pd.DataFrame([
        ("Fix clipped label on the Save button",
         "Adjust the CSS padding so the final letter is visible in the settings dialog."),
        ("Fix duplicate webhook delivery after a retry",
         "When the API times out, the retry worker sends the same event twice. Check the event ID before dispatch and add a regression test."),
        ("Migrate the tenant database to a sharded architecture",
         "Design and implement online schema migration, partition routing and cross-shard transaction recovery. Backfill existing tenants and validate failover and rollback under load.")
    ], columns=FIELDS)
    if examples.title.isin(held.title).any():
        raise ValueError("Example title overlaps test data")
    for title, minutes in zip(examples.title, model.predict(examples)):
        h, m = divmod(round(float(minutes)), 60)
        print(f"{title}: {minutes:.8f} min ({h}h {m:02d}m)")


def main() -> None:
    """Compare Ridge with a training median and paired human estimates."""
    held, median = load_split()
    path = OUT / "duration_regressor.joblib"
    model = joblib.load(path)
    weights = features(model)
    actual = held.duration_minutes.to_numpy()
    pred = model.predict(held[FIELDS])
    if not np.isfinite(pred).all() or min(pred.min(), actual.min()) <= 0:
        raise ValueError("Expected positive finite durations for log axes")
    ridge = errors(actual, pred)
    ridge["log1p_R2"] = float(r2_score(np.log1p(actual), np.log1p(pred)))
    baseline = errors(actual, np.full(len(actual), median))
    human = held.estimate.to_numpy()
    valid = np.isfinite(human) & (human > 0)
    report = {
        "model_sha256": digest(path), "units": "minutes", "test_count": len(actual),
        "ridge": ridge, "training_median": median, "dummy": baseline,
        "improvement_percent": {k: 100 * (baseline[k] - ridge[k]) / baseline[k]
                                for k in ("MAE", "MedAE")},
        "human_benchmark": {"criterion": "finite Estimate minutes > 0", "count": int(valid.sum()),
                            "human": errors(actual[valid], human[valid]),
                            "ridge": errors(actual[valid], pred[valid])}}
    plot(actual, pred)
    for name, payload in (("metrics", report), ("top_features", weights)):
        (OUT / f"duration_{name}.json").write_text(
            json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    sanity(model, held)


if __name__ == "__main__":
    main()
