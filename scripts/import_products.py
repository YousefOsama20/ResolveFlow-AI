"""Stream and normalize Amazon Electronics catalog records from pinned Parquet shards."""

import sqlite3
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from scripts.download_datasets import AMAZON, RAW


def catalog_rows(
    limit: int = 10000, quality: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield catalog rows for distinct parent ASINs in source order.

    An on-disk temporary SQLite index keeps the first row for each ASIN.
    Unparseable or non-finite amounts become null in normalized fields,
    while their original values remain in the raw payload.

    Args:
        limit: Maximum distinct products to emit. Zero requires all ten shards.
        quality: Optional mapping filled with profiling counts on exhaustion.

    Yields:
        Normalized catalog rows with the original payload and source provenance.

    Raises:
        ValueError: If required shards or columns are missing, a parent ASIN
            is invalid, or fewer distinct products exist than requested.
    """
    import pyarrow.parquet as pq

    files = sorted((RAW / "amazon_electronics").glob("*.parquet"))
    if not files or (limit == 0 and len(files) != 10):
        raise ValueError("Download the required Electronics metadata shards first")
    missing = Counter()
    invalid = Counter()
    null_markers = Counter()
    scanned = duplicates = emitted = 0
    with TemporaryDirectory() as directory, closing(sqlite3.connect(Path(directory) / "ids.sqlite")) as seen:
        seen.execute("CREATE TABLE ids (id TEXT PRIMARY KEY) WITHOUT ROWID")
        schemas = {}
        for file in files:
            parquet = pq.ParquetFile(file)
            schema = {field.name: str(field.type) for field in parquet.schema_arrow}
            if not {"parent_asin", "title", "price", "average_rating", "rating_number"} <= schema.keys():
                raise ValueError(f"Unexpected Electronics schema in {file.name}")
            schemas[file.name] = {"columns": schema, "records": parquet.metadata.num_rows}
            if limit and emitted >= limit:
                continue
            for batch in parquet.iter_batches(batch_size=256):
                for row in batch.to_pylist():
                    scanned += 1
                    key = row["parent_asin"]
                    if not isinstance(key, str) or not key.strip():
                        raise ValueError(f"{file.name} row {scanned}: invalid parent_asin")
                    if not seen.execute("INSERT OR IGNORE INTO ids VALUES (?)", (key,)).rowcount:
                        duplicates += 1
                        continue
                    for name, value in row.items():
                        if value is None or value in ("", [], {}):
                            missing[name] += 1
                    values = {}
                    for name in ("price", "average_rating"):
                        value = row[name]
                        if value == "None":
                            null_markers[name] += 1
                            missing[name] += 1
                            value = None
                        try:
                            number = Decimal(str(value)) if value is not None and value != "" else None
                            if number is not None and not number.is_finite():
                                raise InvalidOperation
                            values[name] = number
                        except InvalidOperation:
                            # Preserve source text (including ranges) in payload.
                            invalid[name] += 1
                            values[name] = None
                    emitted += 1
                    yield {"id": key, "title": row["title"], **values,
                           "rating_count": row["rating_number"], "payload": row,
                           "source_revision": AMAZON, "source_file": file.name}
                    if limit and emitted >= limit:
                        break
                if limit and emitted >= limit:
                    break
        if limit and emitted < limit:
            raise ValueError(f"Only {emitted} unique catalog products available for requested {limit}")
    if quality is not None:
        quality.update(records=emitted, scanned=scanned, duplicate_ids=duplicates, missing=dict(missing), non_numeric=dict(invalid), source_null_markers=dict(null_markers), shards=schemas)
