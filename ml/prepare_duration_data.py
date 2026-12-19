"""Prepare JOSSE effort records. Run with the project venv and openpyxl installed."""

import hashlib
import html
import json
import re
import tempfile
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parent / "docs/ai-generated/assignments/fieldwork/FlowMind_Research_Datasets.xlsx"
SUMMARY = ROOT / "reports/duration_cleaning_summary.json"
OUTPUTS = {
    "data": ROOT / "data/durations.csv",
    "mapping": ROOT / "audit/duration_source_mapping.csv",
    "rejections": ROOT / "audit/duration_rejected_rows.csv",
    "duplicates": ROOT / "audit/duration_duplicate_groups.csv",
    "review": ROOT / "audit/duration_leakage_review.csv",
}
HEADERS = ["Jira ID", "Task title", "Description excerpt", "Logged seconds",
           "Logged minutes", "Estimate seconds", "Estimate minutes", "Source URL"]
COLUMNS = ["task_id", "title", "description", "duration_minutes"]
MARKERS = {"", "na", "n/a", "null", "none", "nan", "<na>", "nat", "--"}
HTML = re.compile(r"<!--.*?-->|</?[a-zA-Z][\w:-]*(?:\s[^<>]*)?/?>", re.S)
URL = re.compile(r"(?:https?://|ftp://|www\.)[^\s<>]+", re.I)
NOISE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\ufeff]|[-_=*#~]{4,}")
HINT = re.compile(
    r"\b(?:time spent|actual effort|logged time|hours? spent|took me|completed in|"
    r"resolved in|spent \d+|original estimate|estimated effort|work logged|"
    r"logged effort|time estimate|estimated time|actual duration|estimated duration)\b", re.I
)
EFFORT = re.compile(
    r"\b(?:time spent|actual effort|logged time|original estimate|estimated effort|"
    r"work logged|logged effort|time estimate|estimated time|actual duration|estimated duration)"
    r"\s*[:=]\s*\d+|"
    r"\b(?:spent|took (?:me|us)|completed in|resolved in|estimated at|effort of|"
    r"estimate[d]?|logged|time spent|actual effort|logged time|actual duration)"
    r"\s*(?:[:=~]|was|is|about|nearly|around|approximately|of)?\s*"
    r"\d+(?:\.\d+)?\s*(?:weeks?|days?|hours?|hrs?|minutes?|mins?|[wdhm])\b|"
    r"\b\d+(?:\.\d+)?\s*(?:hours?|minutes?|days?)\s+(?:spent|logged)\b", re.I
)


def sha256(path: Path) -> str:
    """Hash exact file bytes so later edits can be detected."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_source() -> pd.DataFrame:
    """Keep Excel row numbers and preserve literal text while reading JOSSE only."""
    frame = pd.read_excel(SOURCE, sheet_name="JOSSE", engine="openpyxl", keep_default_na=False)
    if list(frame.columns) != HEADERS or frame.empty:
        raise ValueError("Expected the eight JOSSE columns and at least one record.")
    frame.index += 2
    for field in HEADERS[3:7]:
        values = pd.to_numeric(frame[field], errors="coerce")
        if field.startswith("Estimate") and (values.isna() & frame[field].ne("")).any():
            raise ValueError(f"Non-numeric human estimates in {field}")
        frame[field] = values
    if not np.allclose(frame["Estimate seconds"] / 60, frame["Estimate minutes"],
                       rtol=0, atol=1e-8, equal_nan=True):
        raise ValueError("Human estimate units disagree.")
    return frame


def clean_text(value: str) -> str:
    """Preserve technical tokens and timing symptoms, removing markup and noise."""
    text = unicodedata.normalize("NFKC", html.unescape(str(value)))
    text = HTML.sub(" ", text)
    text = URL.sub(" ", text)
    text = re.sub(r"\S+@\S+\.\S+|\{(?:noformat|code|quote)(?::[^}]*)?\}", " ", text)
    text = " ".join(NOISE.sub(" ", text).split())
    return "" if text.casefold() in MARKERS or not any(c.isalnum() for c in text) else text


def distribution(values: pd.Series) -> dict:
    """Describe raw minutes using linear percentiles and a three-IQR upper fence."""
    values = values[np.isfinite(values)].astype(float)
    if values.empty:
        raise ValueError("No finite durations available.")
    q25, median, q75, p95, p99 = values.quantile([.25, .5, .75, .95, .99])
    fence = q75 + 3 * (q75 - q25)
    return {
        "count": len(values), "min": float(values.min()), "p25": q25, "median": median,
        "mean": float(values.mean()), "p75": q75, "p95": p95, "p99": p99,
        "max": float(values.max()), "sample_std": float(values.std()) if len(values) > 1 else None,
        "skewness": float(values.skew()) if len(values) > 2 else None,
        "iqr": q75 - q25, "upper_3iqr_fence": fence,
        "above_3iqr_fence": int((values > fence).sum()), "above_p99": int((values > p99).sum()),
        "below_5": int((values < 5).sum()), "zero": int((values == 0).sum()),
        "negative": int((values < 0).sum()),
    }


def duplicate_groups(data: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Connect identical text and near matches, independently of logged effort."""
    exact = defaultdict(list)
    tokens = []
    for index, (title, body) in enumerate(data[["title", "description"]].values):
        key = (title.casefold(), body.casefold())
        exact[key].append(index)
        words = re.findall(r"\w+", " ".join(key))
        tokens.append(set(words) or set(key))

    # Rare-first prefix filtering limits comparisons without missing Jaccard >= 0.85.
    frequency = Counter(word for words in tokens for word in words)
    postings = defaultdict(list)
    edges = []
    for index, words in enumerate(tokens):
        ordered = sorted(words, key=lambda word: (frequency[word], word))
        prefix = ordered[:len(words) - (85 * len(words) + 99) // 100 + 1]
        candidates = {other for word in prefix for other in postings[word]}
        for other in candidates:
            previous = tokens[other]
            if 100 * min(len(words), len(previous)) < 85 * max(len(words), len(previous)):
                continue
            if 100 * len(words & previous) >= 85 * len(words | previous):
                edges.append((index, other))
        for word in prefix:
            postings[word].append(index)

    graph = coo_matrix((np.ones(len(edges)), ([a for a, b in edges], [b for a, b in edges])),
                       shape=(len(data), len(data)))
    count, labels = connected_components(graph, directed=False)
    groups = pd.DataFrame({"task_id": data["task_id"].to_numpy(), "group_id": labels})
    groups["group_size"] = groups.groupby("group_id")["task_id"].transform("size")
    groups["exact_text_count"] = 1
    repeats = [indices for indices in exact.values() if len(indices) > 1]
    varying = 0
    for indices in repeats:
        groups.loc[indices, "exact_text_count"] = len(indices)
        varying += int(data.iloc[indices]["duration_minutes"].nunique() > 1)
    return groups, {
        "split_groups_including_singletons": int(count),
        "groups_with_multiple_tasks": int((groups.groupby("group_id").size() > 1).sum()),
        "rows_in_multiple_task_groups": int(groups["group_size"].gt(1).sum()),
        "exact_text_groups": len(repeats), "exact_text_groups_with_different_minutes": varying,
        "pairs_at_or_above_0.85_including_exact": len(edges),
    }


def prepare(source: pd.DataFrame) -> tuple[dict[str, pd.DataFrame], dict]:
    """Apply first-failure exclusions, then construct audit tables for retained tasks."""
    data = source[["Jira ID", "Task title", "Description excerpt", "Logged minutes"]].copy()
    data.columns = COLUMNS
    data["task_id"] = data["task_id"].str.strip()
    data["duration_minutes"] = data["duration_minutes"].astype(float)
    minutes = data["duration_minutes"]
    reason = pd.Series("", index=data.index)
    counts = {}

    def reject(mask: pd.Series, label: str) -> None:
        selected = reason.eq("") & mask
        counts[label] = int(selected.sum())
        reason.loc[selected] = label

    reject(data["task_id"].isna() | data["task_id"].eq(""), "missing_id")
    reject(~np.isfinite(minutes), "invalid_minutes")
    reject(minutes <= 0, "nonpositive_minutes")
    reject(~np.isclose(source["Logged seconds"] / 60, minutes, rtol=0, atol=1e-8), "unit_mismatch")
    reject(data["title"].str.strip().eq(""), "missing_title")
    reject(data["description"].str.strip().eq(""), "missing_description")
    reject(minutes < 5, "below_5_minutes")
    for field in ("title", "description"):
        data[field] = data[field].map(clean_text)
        reject(data[field].eq(""), f"empty_cleaned_{field}")

    reviews = []
    for index, row in data.loc[reason.eq("")].iterrows():
        for field in ("title", "description"):
            text = row[field]
            explicit = EFFORT.search(text)
            match = explicit or HINT.search(text)
            if match:
                reviews.append((index, row["task_id"], field, match.group(),
                                "quarantine" if explicit else "review_context",
                                text[max(0, match.start()-40):match.end()+60]))
    review = pd.DataFrame(reviews, columns=["source_row", "task_id", "field", "match", "decision", "context"])
    flagged = review.loc[review["decision"].eq("quarantine"), "source_row"]
    reject(data.index.isin(flagged), "possible_effort_leakage")
    reject(data.loc[reason.eq(""), "task_id"].duplicated().reindex(data.index, fill_value=False),
           "duplicate_source_id")
    rejected = data.loc[reason.ne(""), ["task_id"]].copy()
    rejected.insert(0, "source_row", rejected.index)
    rejected["reason"] = reason.loc[rejected.index]
    kept = data.loc[reason.eq("")].copy()
    if kept.empty:
        raise ValueError("No usable JOSSE records.")
    mapping = source.loc[kept.index, ["Logged seconds", "Estimate minutes", "Source URL"]].copy()
    mapping.insert(0, "source_row", kept.index)
    mapping.insert(0, "task_id", kept["task_id"])
    mapping["excerpt_at_limit"] = source.loc[kept.index, "Description excerpt"].str.len().eq(600)
    groups, duplicate_stats = duplicate_groups(kept)
    summary = {
        "sheet": "JOSSE", "rows_loaded": len(source), "dropped_by_first_reason": counts,
        "rows_dropped": len(rejected), "final_rows": len(kept),
        "before_minutes": distribution(minutes), "after_minutes": distribution(kept["duration_minutes"]),
        "estimates_before": int(source["Estimate minutes"].count()),
        "estimates_after": int(mapping["Estimate minutes"].count()),
        "excerpt_limit_before": int(source["Description excerpt"].str.len().eq(600).sum()),
        "excerpt_limit_after": int(mapping["excerpt_at_limit"].sum()),
        "review_rows": len(review), "retained_review_tasks": int(review["task_id"].isin(kept["task_id"]).groupby(review["task_id"]).any().sum()),
        "duplicate_analysis": duplicate_stats,
        "group_rule": "Connected components of title + description word-set Jaccard >= 0.85. Use group_id for every split.",
        "target_policy": "Raw logged minutes >= 5. No upper trimming. Fit any upper cutoff only within training folds.",
    }
    return {"data": kept, "mapping": mapping, "rejections": rejected,
            "duplicates": groups, "review": review}, summary


def main() -> None:
    """Stage all outputs and publish the hash manifest last."""
    digest = sha256(SOURCE)
    tables, report = prepare(read_source())
    if digest != sha256(SOURCE):
        raise RuntimeError("Source changed during preparation.")
    report["source_sha256"] = digest
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        hashes = {}
        for name, path in OUTPUTS.items():
            output = Path(folder) / path.name
            tables[name].to_csv(output, index=False, encoding="utf-8", lineterminator="\n")
            hashes[path.name] = sha256(output)
        report["output_sha256"] = hashes
        manifest = Path(folder) / SUMMARY.name
        manifest.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        for path in [*OUTPUTS.values(), SUMMARY]:
            path.parent.mkdir(parents=True, exist_ok=True)
            (Path(folder) / path.name).replace(path)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
