"""Collect Firefox defects once, then rebuild the Module 1 dataset offline."""

import csv
import hashlib
import html
import json
import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "raw_bugzilla.json"
API = "https://bugzilla.mozilla.org/rest/bug"
MAPPING = {"S1": "Critical", "S2": "Critical", "S3": "Moderate", "S4": "Basic"}
QUOTAS = {"Critical": 1650, "Moderate": 1650, "Basic": 1650}
FIELDS = "id,summary,description,component,severity,creation_time"


def now():
    return datetime.now(timezone.utc).isoformat()


def save_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def request_batch(url):
    request = Request(url, headers={"User-Agent": "FlowMind-Student-Research/1.0"})
    for attempt in range(5):
        time.sleep(1)
        try:
            with urlopen(request, timeout=90) as response:
                return json.load(response)["bugs"]
        except (URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as error:
            if isinstance(error, HTTPError) and error.code not in (408, 429, 500, 502, 503, 504):
                raise
            if attempt == 4:
                raise
            delay = 2 ** (attempt + 1)
            if isinstance(error, HTTPError):
                retry = error.headers.get("Retry-After", "")
                if retry.isdigit():
                    delay = max(delay, int(retry))
            print(f"Retrying in {delay}s: {error}", flush=True)
            time.sleep(delay)


def collect():
    if RAW.exists():
        cache = json.loads(RAW.read_text(encoding="utf-8"))
    else:
        cache = {"started_utc": now(), "queries": [], "bugs": [], "finished": []}
    for tier, quota in QUOTAS.items():
        if tier in cache["finished"]:
            continue
        levels = [level for level, label in MAPPING.items() if label == tier]
        offset = sum(row["severity"] in levels for row in cache["bugs"])
        while offset < quota:
            params = {"product": "Firefox", "type": "defect", "severity": levels,
                      "order": "bug_id DESC", "limit": min(250, quota - offset),
                      "offset": offset, "include_fields": FIELDS}
            url = API + "?" + urlencode(params, doseq=True)
            rows = request_batch(url)
            if any(row.get("severity") not in levels or "description" not in row for row in rows):
                raise ValueError("Unexpected API response. Check severity and description fields.")
            cache["queries"].append({"url": url, "params": params, "received": len(rows),
                                     "fetched_utc": now()})
            cache["bugs"].extend(rows)
            offset += len(rows)
            if len(rows) < params["limit"] or offset >= quota:
                cache["finished"].append(tier)
            save_json(RAW, cache)
            print(f"{tier}: {offset} cached", flush=True)
            if tier in cache["finished"]:
                break
    return cache


NULLS = {"", "na", "n/a", "null", "none", "nan", "<na>", "nat", "--"}
ANNOTATION = re.compile(
    r"\b(?:severity|priority|tier|complexity|importance)\s*(?:is\s+|[:=\-]\s*)?"
    r"(?:[sp][0-5]|basic|moderate|critical|high|low|normal|major|minor|blocker|trivial)\b"
    r"|\b[sp][0-5]\b", re.I
)
NOISE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\ufeff]|[-_=*#~]{4,}")
URL = re.compile(r"(?i)(?:https?://|ftp://|www\.)[^\s<>]+")
TAG = re.compile(r"</?[a-zA-Z][\w:-]*(?:\s[^<>]*)?/?>|<!--.*?-->", re.S)


def clean_text(value):
    text = unicodedata.normalize("NFKC", html.unescape(value or ""))
    text = TAG.sub(" ", text)
    text = URL.sub(" ", text)
    text = re.sub(r"\S+@\S+\.\S+", " ", text)
    text = NOISE.sub(" ", text)
    text = " ".join(ANNOTATION.sub(" ", text).split())
    if text.casefold() in NULLS or not any(char.isalnum() for char in text):
        return ""
    return text


def write_csv(path, headers, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(headers)
        writer.writerows(rows)
    temporary.replace(path)


def near_duplicates(records):
    """Find pairs sharing >= 85% Jaccard similarity on title + description words."""
    tokens = [set(re.findall(r"\w+", (title + " " + body).casefold()))
              for _, title, body, _, _ in records]
    frequency = Counter(word for words in tokens for word in words)
    postings = defaultdict(list)
    for index, words in enumerate(tokens):
        ordered = sorted(words, key=lambda word: (frequency[word], word))
        prefix = ordered[:len(words) - (85 * len(words) + 99) // 100 + 1]
        candidates = {other for word in prefix for other in postings[word]}
        for other in sorted(candidates):
            previous = tokens[other]
            if min(len(words), len(previous)) < 0.85 * max(len(words), len(previous)):
                continue
            score = len(words & previous) / len(words | previous)
            if score >= 0.85:
                yield records[other][0], records[index][0], round(score, 5)
        for word in prefix:
            postings[word].append(index)


def prepare(cache):
    bugs = cache["bugs"]
    groups = defaultdict(list)
    rejected = []
    conflicts = []
    seen_ids = set()
    annotations = 0
    for bug in bugs:
        source = bug["id"]
        tier = MAPPING.get(bug.get("severity"))
        title = clean_text(bug.get("summary"))
        body = clean_text(bug.get("description"))
        category = clean_text(bug.get("component")).casefold()
        if source in seen_ids:
            rejected.append((source, "duplicate_source_id"))
            continue
        seen_ids.add(source)
        fields = {"tier": tier, "title": title, "description": body, "category": category}
        missing = next((key for key, value in fields.items() if not value), None)
        if missing:
            rejected.append((source, "missing_" + missing))
            continue
        if ANNOTATION.search(bug["summary"] + " " + bug["description"]):
            annotations += 1
        key = (title.casefold(), body.casefold(), category)
        groups[key].append((source, title, body, category, tier))

    kept = []
    for group in groups.values():
        if len({row[-1] for row in group}) > 1:
            conflicts.extend(group)
            rejected.extend((row[0], "conflicting_label") for row in group)
            continue
        kept.append(group[0])
        for row in group[1:]:
            reason = "exact_duplicate" if row[1:] == group[0][1:] else "case_duplicate"
            rejected.append((row[0], reason))

    pairs = list(near_duplicates(kept))
    source_info = {bug["id"]: bug for bug in bugs}
    audit = ROOT / "audit"
    columns = ["title", "description", "category", "tier"]
    write_csv(audit / "rejected_rows.csv", ["bug_id", "reason"], rejected)
    write_csv(audit / "conflicting_labels.csv", ["bug_id", *columns], conflicts)
    write_csv(audit / "near_duplicates.csv", ["bug_id_a", "bug_id_b", "jaccard"], pairs)
    write_csv(audit / "source_mapping.csv",
              ["csv_row", "bug_id", "severity", "tier", "created_utc", "source_url"],
              ((index, row[0], source_info[row[0]]["severity"], row[-1],
                source_info[row[0]]["creation_time"],
                f"https://bugzilla.mozilla.org/show_bug.cgi?id={row[0]}")
               for index, row in enumerate(kept, start=2)))
    destination = ROOT / "data" / "tasks.csv"
    write_csv(destination, columns, (row[1:] for row in kept))
    reasons = dict.fromkeys(["duplicate_source_id", "missing_tier", "missing_title",
                             "missing_description", "missing_category", "conflicting_label",
                             "exact_duplicate", "case_duplicate"], 0)
    reasons.update(Counter(reason for _, reason in rejected))
    assert len(kept) + sum(reasons.values()) == len(bugs)
    after = Counter(row[-1] for row in kept)
    ranges = {}
    for tier in QUOTAS:
        dates = [source_info[row[0]]["creation_time"] for row in kept if row[-1] == tier]
        if dates:
            ranges[tier] = [min(dates), max(dates)]
    summary = {
        "rows_loaded": len(bugs),
        "source_severity": Counter(bug.get("severity") for bug in bugs),
        "before": Counter(MAPPING.get(bug.get("severity"), "unmapped") for bug in bugs),
        "dropped_by_first_reason": reasons,
        "rows_dropped": len(rejected),
        "final_rows": len(kept),
        "after": after,
        "largest_to_smallest": round(max(after.values()) / min(after.values()), 4)
        if len(after) == 3 else None,
        "near_duplicate_pairs_for_grouped_split_review": len(pairs),
        "rows_with_annotation_pattern_before_deduplication": annotations,
        "retained_creation_ranges_utc": ranges,
    }
    report = {
        **summary,
        "mapping": MAPPING,
        "source": API,
        "fetch_started_utc": cache["started_utc"],
        "fetch_finished_utc": cache["queries"][-1]["fetched_utc"],
        "sampling": "Newest public Firefox defects by descending bug ID separately per tier. "
                    "S1 and S2 share the Critical quota. Equal quotas change natural prevalence "
                    "and cover different dates. No synthetic rows or replication.",
        "requested_per_tier": QUOTAS,
        "description_source": "Bugzilla description (Comment 0 only). Summary and component "
                              "are tracker values at fetch time and may have been edited.",
        "near_duplicate_rule": "Title and description word-set Jaccard >= 0.85. "
                               "Retained for review. Group connected pairs before splitting.",
        "raw_sha256": hashlib.sha256(RAW.read_bytes()).hexdigest(),
        "tasks_sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "queries": cache["queries"],
    }
    save_json(ROOT / "reports" / "data_cleaning_summary.json", report)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    prepare(collect())
