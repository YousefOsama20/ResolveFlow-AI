"""Validate pinned datasets and produce processed artifacts and quality reports."""

import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from scripts.download_datasets import RAW, manifest, verify, write_json

REPORTS = RAW.parent / "reports"


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Construct a JSON object while rejecting repeated keys.

    Args:
        pairs: Ordered key-value pairs from the JSON decoder.

    Returns:
        A mapping with one entry per key.

    Raises:
        ValueError: If a key occurs more than once.
    """
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate key in source JSON")
    return obj


def load_retail() -> dict[str, Any]:
    """Read the local retail benchmark database.

    Returns:
        The parsed source collections with fractional numbers stored as Decimal.

    Raises:
        OSError: If the source file cannot be read.
        ValueError: If the source contains invalid JSON or duplicate keys.
    """
    path = RAW / "tau2_retail" / "db.json"
    return json.loads(path.read_bytes(), parse_float=Decimal, object_pairs_hook=unique_object)


def retail_quality(db: dict[str, Any]) -> dict[str, Any]:
    """Validate retail record layouts and profile relationships.

    Count mismatched order links, payment references, fulfillment items,
    and net payment totals in the report.

    Args:
        db: Parsed users, orders, and products keyed by source ID.

    Returns:
        Record counts, source columns, order statuses, and relationship issue counts.

    Raises:
        ValueError: If collections, record layouts, or variant identifiers are invalid.
    """
    if set(db) != {"users", "orders", "products"}:
        raise ValueError("Unexpected retail collections")
    users, orders, products = (db[key] for key in ("users", "orders", "products"))
    for collection, id_field, required in (
        (users, "user_id", {"address", "email", "name", "orders", "payment_methods"}),
        (orders, "order_id", {"address", "fulfillments", "items", "payment_history", "status", "user_id"}),
        (products, "product_id", {"name", "variants"}),
    ):
        for key, row in collection.items():
            if key != row.get(id_field) or set(row) != required | {id_field}:
                raise ValueError(f"Invalid {id_field} record {key}")
    variants = {}
    for product_id, product in products.items():
        for key, row in product["variants"].items():
            if key != row["item_id"] or key in variants:
                raise ValueError(f"Invalid or duplicate variant {key}")
            variants[key] = product_id
    issues = Counter()
    for key, order in orders.items():
        user = users.get(order["user_id"])
        issues["missing_order_customer"] += user is None
        issues["missing_customer_order_backlink"] += user is not None and key not in user["orders"]
        for row in order["items"]:
            issues["invalid_order_item_variant"] += variants.get(row["item_id"]) != row["product_id"]
        for row in order["payment_history"]:
            issues["unknown_payment_method"] += user is not None and row["payment_method_id"] not in user["payment_methods"]
        item_ids = {row["item_id"] for row in order["items"]}
        for row in order["fulfillments"]:
            issues["unlisted_fulfillment_item"] += len(set(row["item_ids"]) - item_ids)
        issues["payment_amount_differs_from_item_total"] += sum(
            row["amount"] if row["transaction_type"] == "payment" else -row["amount"]
            for row in order["payment_history"]
        ) != sum(row["price"] for row in order["items"])
    for key, user in users.items():
        issues["invalid_customer_order_link"] += sum(orders.get(order, {}).get("user_id") != key for order in user["orders"])
    return {
        "records": {**{key: len(items) for key, items in db.items()}, "variants": len(variants),
                    "order_items": sum(len(o["items"]) for o in orders.values()),
                    "payment_transactions": sum(len(o["payment_history"]) for o in orders.values()),
                    "payment_methods": sum(len(u["payment_methods"]) for u in users.values()),
                    "fulfillments": sum(len(o["fulfillments"]) for o in orders.values())},
        "columns": {key: sorted(next(iter(items.values()))) for key, items in db.items()},
        "statuses": dict(Counter(row["status"] for row in orders.values())),
        "relationships": dict(issues),
    }


def validate(amazon_limit: int = 10000) -> dict[str, Any]:
    """Verify and profile the pinned retail, Bitext, and Electronics sources.

    Write Bitext splits, normalized Electronics JSONL, a retail baseline,
    and JSON quality reports. Replace the catalog output after successful streaming.

    Args:
        amazon_limit: Distinct Electronics products to process. Zero uses all shards.

    Returns:
        Quality metrics keyed by source.

    Raises:
        ValueError: If a source fails validation, including orders without
            customers or items with invalid variant references.
        OSError: If a source or generated artifact cannot be read or written.
    """
    from scripts.download_datasets import SOURCES
    from scripts.import_products import catalog_rows
    from scripts.preprocess_bitext import prepare
    for source in SOURCES:
        verify(source)
    retail = retail_quality(load_retail())
    relationships = retail["relationships"]
    if any(relationships[key] for key in ("missing_order_customer", "invalid_order_item_variant")):
        raise ValueError(f"Retail referential integrity failed: {relationships}")
    bitext = prepare()
    amazon = {}
    path = RAW.parent / "processed" / "products" / "electronics.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as stream:
        temporary = Path(stream.name)
        try:
            for row in catalog_rows(amazon_limit, amazon):
                stream.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        except BaseException:
            stream.close()
            temporary.unlink()
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    from scripts.import_retail import retail_rows
    write_json(RAW.parent / "processed" / "retail" / "baseline.json", {
        table.name: json.loads(json.dumps(rows, default=str))
        for table, rows in retail_rows(load_retail()).items()
    })
    root = RAW / "tau2_retail"
    tasks = json.loads((root / "tasks.json").read_bytes())
    splits = json.loads((root / "split_tasks.json").read_bytes())
    retail["tasks"] = len(tasks)
    retail["task_splits"] = {name: len(ids) for name, ids in splits.items()}
    report = {"tau2_retail": retail, "bitext": bitext, "amazon_electronics": amazon}
    write_json(REPORTS / "data_quality_report.json", report)
    write_json(REPORTS / "dataset_profile.json", {
        source: {"files": manifest(source), "profile": report[source]} for source in SOURCES
    })
    return report
