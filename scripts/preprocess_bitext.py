"""Build labeled Bitext splits and retain provenance for each inquiry."""

import csv
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any

from scripts.download_datasets import BITEXT, BITEXT_FILE, RAW, write_json


def normalize(text: str) -> str:
    """Normalize an inquiry for duplicate matching.

    Args:
        text: Original inquiry text.

    Returns:
        Case-folded Unicode word tokens joined by single spaces.

    Example:
        >>> normalize('  WHERE is my order? ')
        'where is my order'
    """
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold()))


def prepare() -> dict[str, Any]:
    """Write train, validation, and test splits for the pinned Bitext data.

    Group exact and normalized duplicates and cluster inquiries within two
    Levenshtein edits. Assign whole clusters using an intent-weighted penalty
    with 80/10/10 targets and keep the source record number in each output row.

    Returns:
        Source, duplicate, label-distribution, and split counts.

    Raises:
        ValueError: If source columns are unexpected or a row lacks a valid
            inquiry, intent, or category.
        OSError: If the source or split files cannot be read or written.
    """
    from rapidfuzz.distance import Levenshtein

    with (RAW / "bitext" / BITEXT_FILE).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    expected = {"instruction", "intent", "category", "tags", "response"}
    if not rows or set(rows[0]) != expected:
        raise ValueError("Unexpected Bitext columns")
    unique = {}
    groups = defaultdict(list)
    line_by_record = {}
    for line, row in enumerate(rows, 2):
        if set(row) != expected or any(row[key] is None for key in expected):
            raise ValueError(f"Malformed Bitext record {line}")
        normalized = normalize(row["instruction"])
        if not normalized or not row["intent"].strip() or not row["category"].strip():
            raise ValueError(f"Missing Bitext inquiry or label in record {line}")
        record_key = tuple(row.values())
        unique.setdefault(record_key, row)
        line_by_record.setdefault(record_key, line - 1)
    for row in unique.values():
        groups[normalize(row["instruction"])].append(row)
    keys = sorted(groups, key=lambda s: (len(s), s))
    parent = list(range(len(keys)))

    def root(index: int) -> int:
        """Find the cluster representative and shorten its parent chain."""
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    # A pair within two edits of strings of length >= 12 shares at
    # least one of three disjoint fragments from the shorter string.
    fragments = defaultdict(list)
    sizes = defaultdict(list)
    for index, key in enumerate(keys):
        length = len(key)
        if length >= 12:
            seen = set()
            for offset in range(3):
                for prior in sizes.get(length - offset, ()):
                    # Short-string comparisons use the exact edit threshold below.
                    if len(keys[prior]) < 12:
                        seen.add(prior)
            for size in {n // 3 for n in range(max(12, length - 2), length + 1)}:
                for offset in range(length - size + 1):
                    seen.update(fragments.get(key[offset:offset + size], ()))
            for prior in seen:
                if length - len(keys[prior]) <= 2 and Levenshtein.distance(key, keys[prior], score_cutoff=2) <= 2:
                    parent[root(index)] = root(prior)
            size = length // 3
            for offset in {0, size, 2 * size}:
                fragments[key[offset:offset + size]].append(index)
        else:
            for prior in sizes.get(length, []) + sizes.get(length - 1, []) + sizes.get(length - 2, []):
                if Levenshtein.distance(key, keys[prior], score_cutoff=2) <= 2:
                    parent[root(index)] = root(prior)
        sizes[length].append(index)

    clusters = defaultdict(list)
    for index, key in enumerate(keys):
        clusters[root(index)].extend(groups[key])
    totals = Counter(row["intent"] for row in unique.values())
    splits = {name: [] for name in ("train", "validation", "test")}
    counts = {name: Counter() for name in splits}
    targets = dict(zip(splits, (0.8, 0.1, 0.1)))
    for group in sorted(clusters.values(), key=len, reverse=True):
        labels = Counter(row["intent"] for row in group)

        def cost(name: str) -> float:
            """Calculate the intent-weighted penalty for assigning the current cluster."""
            return sum(
                (2 * (counts[name][label] - totals[label] * targets[name]) * n + n * n)
                / (totals[label] * targets[name])
                for label, n in labels.items()
            )

        split = min(splits, key=cost)
        counts[split].update(labels)
        splits[split].extend({
            "inquiry": row["instruction"], "intent": row["intent"],
            "category": row["category"], "response": row["response"] or None,
            "metadata": {"tags": row["tags"]},
            "provenance": {"source": "bitext", "revision": BITEXT, "file": BITEXT_FILE,
                           "record_number": line_by_record[tuple(row.values())]},
        } for row in group)
    target = RAW.parent / "processed" / "nlp"
    for name, records in splits.items():
        write_json(target / f"{name}.json", records)
    return {
        "records": len(rows), "columns": sorted(expected), "language": "English (source card)",
        "missing": {key: sum(not row[key].strip() for row in rows) for key in expected},
        "categories": dict(Counter(row["category"] for row in rows)),
        "intents": dict(Counter(row["intent"] for row in rows)),
        "exact_duplicate_rows": len(rows) - len(unique),
        "normalized_inquiries": len(groups), "near_duplicate_clusters": len(clusters),
        "conflicting_label_clusters": sum(len({r["intent"] for r in g}) > 1 for g in clusters.values()),
        "splits": counts,
    }

