"""Validate the published Module 2 CSVs against JOSSE without writing files."""

import json
import sys

import numpy as np
import pandas as pd

from prepare_duration_data import COLUMNS, EFFORT, OUTPUTS, SOURCE, SUMMARY, prepare, read_source, sha256


def check(condition: bool, label: str) -> None:
    """Stop on the first failed invariant to avoid misleading downstream results."""
    if not condition:
        raise ValueError(label)
    print(f"PASS  {label}")


def validate() -> None:
    """Check integrity, independent source joins and a full cleaning replay."""
    report = json.loads(SUMMARY.read_text(encoding="utf-8"))
    check(report["source_sha256"] == sha256(SOURCE), "Source workbook SHA-256")
    hashes = {path.name: sha256(path) for path in OUTPUTS.values()}
    check(hashes == report["output_sha256"], "All five CSV SHA-256 hashes")
    tables = {name: pd.read_csv(path, keep_default_na=False, float_precision="round_trip")
              for name, path in OUTPUTS.items()}
    data, mapping = tables["data"], tables["mapping"]
    rejected, groups, review = tables["rejections"], tables["duplicates"], tables["review"]
    check(not data.empty and list(data) == COLUMNS, "Nonempty four-column schema")
    ids = data["task_id"]
    check(ids.is_unique and ids.str.fullmatch(r"\S+").all(), "Unique nonblank task IDs")
    for field in ("title", "description"):
        text = data[field]
        check(text.str.contains(r"[^\W_]").all() and
              not text.str.contains(r"^\s|\s$|\s{2,}|[\r\n]").any() and
              not text.str.contains(EFFORT).any(), f"Clean {field}, no explicit effort pattern")
    minutes = data["duration_minutes"]
    check(np.isfinite(minutes).all() and minutes.ge(5).all(), "Finite raw minutes >= 5")

    source = read_source()
    rows = pd.concat([mapping["source_row"], rejected["source_row"]])
    check(sorted(rows) == list(source.index), "Every source row accounted for exactly once")
    kept = source.loc[mapping["source_row"]].reset_index(drop=True)
    check(ids.equals(mapping["task_id"]) and ids.equals(kept["Jira ID"].str.strip()) and
          np.array_equal(minutes, kept["Logged minutes"]) and
          np.allclose(minutes * 60, kept["Logged seconds"], rtol=0, atol=1e-6),
          "Jira IDs and raw targets match workbook minutes and seconds")
    estimates = pd.to_numeric(mapping["Estimate minutes"].replace("", np.nan))
    check(np.allclose(estimates, kept["Estimate minutes"], rtol=0, atol=1e-8, equal_nan=True),
          "Human estimates and missing values preserved in audit only")
    blocked = review.loc[review["decision"].eq("quarantine"), "source_row"]
    check(not mapping["source_row"].isin(blocked).any(), "Quarantined rows excluded")
    check(groups["task_id"].equals(ids) and groups["group_size"].equals(
        groups.groupby("group_id")["task_id"].transform("size")) and
        groups.groupby([data["title"].str.casefold(), data["description"].str.casefold()])
        ["group_id"].nunique().max() == 1, "Group coverage, sizes and identical-text isolation")

    expected, stats = prepare(source)
    for name, frame in expected.items():
        # Compare serialized values so blank estimates and literal strings stay distinct.
        content = frame.to_csv(index=False, lineterminator="\n").encode("utf-8")
        check(content == OUTPUTS[name].read_bytes(), f"Source replay matches {name}")
    check(all(report[key] == value for key, value in stats.items()),
          "Summary counts, distributions and duplicate statistics")
    tail = stats["after_minutes"]
    dup = stats["duplicate_analysis"]
    print(f"WARN  {tail['above_p99']} above P99 ({tail['p99']} min), max {tail['max']} min")
    print(f"WARN  {estimates.isna().sum()} missing estimates, {estimates.count()} available")
    print(f"WARN  {stats['excerpt_limit_after']} excerpts at 600 characters")
    print(f"WARN  {stats['retained_review_tasks']} retained tasks with timing language")
    print(f"WARN  {dup['groups_with_multiple_tasks']} multi-task groups, "
          f"{dup['exact_text_groups_with_different_minutes']} exact-text groups with varying effort")
    print(f"FINAL PASS  {len(data)} retained, {len(rejected)} rejected")


if __name__ == "__main__":
    try:
        validate()
    except Exception as error:
        sys.exit(f"FINAL FAIL  {type(error).__name__}: {error}")
