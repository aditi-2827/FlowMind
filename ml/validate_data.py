"""Read-only Module 1 checks. Run python ml/validate_data.py --help for options."""

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

import pandas as pd


DATA_DIR = Path(__file__).resolve().parent / "data"
TIERS = ("Basic", "Moderate", "Critical")
NULL_MARKERS = {"na", "n/a", "null", "none", "nan", "<na>", "nat"}
LEAKAGE = re.compile(
    r"\b(priority|severity|tier|label|target|importance|complexity|resolution|"
    r"status|completed|completion|resolved|actual|logged|deadline|assignee|"
    r"prediction|predicted|rationale|time spent|closed)\b"
)


def read_tables(path):
    if path.suffix.lower() in {".csv", ".tsv"}:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, delimiter="\t" if path.suffix.lower() == ".tsv" else ",",
                                strict=True)
            header = next(reader, [])
            records = []
            for row in reader:
                if not row:
                    row = [""] * len(header)
                if len(row) != len(header):
                    raise ValueError(f"line {reader.line_num}: expected {len(header)} fields, got {len(row)}")
                records.append(row)
            yield path.name, pd.DataFrame(records, columns=header)
    elif path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook

        book = load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in book:
                rows = sheet.values
                header = list(next(rows, ()))
                yield f"{path.name} / {sheet.title}", pd.DataFrame(list(rows), columns=header)
        finally:
            book.close()
    else:
        raise ValueError("unsupported format: provide CSV, TSV or XLSX")


def normalise(value):
    return " ".join(str(value).casefold().split())


def audit(name, frame, args):
    print(f"\n{name}: {len(frame)} rows")
    errors = []
    for column, series in frame.items():
        kind = pd.api.types.infer_dtype(series, skipna=True)
        print(f"  {column!r}: {series.dtype} ({kind})")
    if frame.empty:
        errors.append("No data rows")
    names = [normalise(column) for column in frame.columns]
    if len(names) != len(set(names)) or any(
        not isinstance(column, str) or not column.strip() for column in frame.columns
    ):
        print("FAIL: provide unique, nonblank text headers, including after case/space cleanup.")
        return None

    duplicates = int(frame.duplicated().sum())
    print(f"  Exact duplicate rows beyond first: {duplicates}")
    if duplicates:
        errors.append("Review and remove exact duplicate rows")

    required = [*args.features, args.target]
    for column in frame.columns:
        key = re.sub(r"[^a-z0-9]+", " ", normalise(column))
        if column != args.target and LEAKAGE.search(key):
            errors.append(f"Review possible leakage in {column!r} and exclude it from inputs")
        if column != column.strip():
            errors.append(f"Trim header {column!r}")

    cleaned = {}
    for column in required:
        if column not in frame:
            errors.append(f"Missing exact column {column!r}: supply it or configure the field name")
            continue
        series = frame[column]
        values = series.map(normalise)
        nulls = series.isna()
        blanks = values.eq("") & ~nulls
        markers = values.isin(NULL_MARKERS) & ~nulls
        missing = nulls | blanks | markers
        nontext = ~series.map(lambda value: isinstance(value, str)) & ~missing
        print(f"  {column!r}: null={nulls.sum()}, blank={blanks.sum()}, "
              f"null-like={markers.sum()}, non-text={nontext.sum()}")
        if missing.any() or nontext.any():
            errors.append(f"Resolve missing or non-text values in {column!r}")
        cleaned[column] = values.mask(missing)
        present = series[~missing]
        if present.map(lambda value: str(value) != str(value).strip()).any():
            errors.append(f"Trim surrounding whitespace in {column!r}")
        if column == args.features[2]:
            variants = present.groupby(values[~missing]).nunique()
            if (variants > 1).any():
                errors.append(f"Standardise category casing/spacing: {variants[variants > 1].index.tolist()}")

    if args.target in cleaned:
        counts = Counter(frame[args.target][cleaned[args.target].notna()])
        print("  Exact target distribution (nonmissing values):")
        for label, count in counts.items():
            print(f"    {label!r}: {count} ({count / sum(counts.values()):.1%})")
        for tier in TIERS:
            if not counts[tier]:
                print(f"    {tier!r}: 0")
        if set(counts) - set(TIERS):
            errors.append(f"Review unexpected labels and use exactly {TIERS}")
        if any(not counts[tier] for tier in TIERS):
            errors.append("Collect reviewed examples of each missing tier")
        elif max(counts[t] for t in TIERS) > args.max_ratio * min(counts[t] for t in TIERS):
            errors.append(f"Class ratio exceeds {args.max_ratio:g}:1; review minority coverage")

    if len(cleaned) == len(required):
        valid = pd.DataFrame(cleaned).dropna()
        repeated = int(valid.duplicated(args.features).sum())
        conflicts = int((valid.groupby(args.features)[args.target].nunique() > 1).sum())
        print(f"  Repeated normalised inputs beyond first: {repeated}; conflicting groups: {conflicts}")
        if repeated:
            errors.append("Review repeated inputs, reconcile conflicting labels and prevent split overlap")
    for error in errors:
        print(f"  FAIL: {error}")
    if not errors:
        print("  PASS")
    return not errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=DATA_DIR)
    parser.add_argument("--features", nargs=3, default=["title", "description", "category"],
                        metavar=("TITLE", "DESCRIPTION", "CATEGORY"))
    parser.add_argument("--target", default="tier", help="Exact target header (default: tier)")
    parser.add_argument("--max-ratio", type=float, default=3, help="Largest/smallest class limit (default: 3)")
    args = parser.parse_args()
    if not 1 <= args.max_ratio < float("inf") or len(set(args.features + [args.target])) != 4:
        parser.error("Use four distinct headers and a finite class ratio of at least 1.")
    paths = sorted(p for p in args.path.rglob("*") if p.is_file() and p.name != ".gitkeep") if args.path.is_dir() else [args.path]
    if not paths or not args.path.exists():
        print(f"FAIL: no dataset found at {args.path}. Supply a labelled CSV, TSV or XLSX file.")
        return 1
    print(f"Inputs: {args.features}; target: {args.target!r}; ratio limit: {args.max_ratio:g}:1")
    print("Text files preserve raw strings. Each table and the combined dataset must pass.")
    tables = []
    passed = True
    for path in paths:
        try:
            for name, frame in read_tables(path):
                result = audit(name, frame, args)
                if result is not None:
                    tables.append(frame)
                if not result:
                    passed = False
        except Exception as error:
            print(f"FAIL: {path}: {error}")
            passed = False
    if len(tables) > 1:
        combined = pd.concat(tables, ignore_index=True)
        passed = audit("All tables", combined, args) and passed
    if passed and tables:
        print("\nPASS: all automated checks passed.")
        return 0
    print("\nFAIL: resolve the reported issues before training.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
