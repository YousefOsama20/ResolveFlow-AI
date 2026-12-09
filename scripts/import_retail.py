"""Transform pinned retail data and seed the PostgreSQL business environment."""

from collections.abc import Iterable
from itertools import islice
from typing import Any, cast

from sqlalchemy import Table, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection

from backend.app.db.session import connect
from backend.app.models import platform
from backend.app.models import tables as t
from scripts.download_datasets import SOURCES, TAU, verify, write_json
from scripts.import_policies import policy_records
from scripts.import_products import catalog_rows
from scripts.validate_data import REPORTS, load_retail, retail_quality


def retail_rows(db: dict[str, Any]) -> dict[Table, list[dict[str, Any]]]:
    """Normalize the benchmark database into table-specific rows.

    Preserve source order for positions in items, fulfillments, and
    payment history. Store gift-card balances as strings inside JSON.

    Args:
        db: Parsed benchmark users, orders, and products keyed by source ID.

    Returns:
        Insert-ready rows grouped by destination table.

    Raises:
        ValueError: If a payment method's record ID differs from its map key.
    """
    datasets = {table: [] for table in (
        t.customer, t.payment_method, t.product, t.variant, t.order,
        t.order_item, t.fulfillment, t.payment_transaction,
    )}
    for key, row in db["users"].items():
        datasets[t.customer].append({
            "id": key, "email": row["email"], "name": row["name"], "address": row["address"],
            "source_order_ids": row["orders"], "source_revision": TAU,
        })
        for method_id, method in row["payment_methods"].items():
            if method_id != method["id"]:
                raise ValueError(f"Inconsistent payment method ID {method_id}")
            datasets[t.payment_method].append({
                "customer_id": key, "id": method_id, "kind": method["source"],
                "details": {k: str(v) if k == "balance" else v for k, v in method.items() if k not in ("id", "source")},
            })
    for key, row in db["products"].items():
        datasets[t.product].append({"id": key, "name": row["name"], "source_revision": TAU})
        for item_id, variant in row["variants"].items():
            datasets[t.variant].append({
                "id": item_id, "product_id": key, "price": variant["price"],
                "available": variant["available"], "options": variant["options"],
            })
    for key, row in db["orders"].items():
        datasets[t.order].append({
            "id": key, "customer_id": row["user_id"], "status": row["status"],
            "address": row["address"], "action_details": {}, "source_revision": TAU,
        })
        for pos, item in enumerate(row["items"]):
            datasets[t.order_item].append({"order_id": key, "position": pos, **item})
        for pos, fulfillment in enumerate(row["fulfillments"]):
            datasets[t.fulfillment].append({
                "order_id": key, "position": pos,
                "tracking_ids": fulfillment["tracking_id"], "item_ids": fulfillment["item_ids"],
            })
        for pos, payment in enumerate(row["payment_history"]):
            datasets[t.payment_transaction].append({
                "order_id": key, "position": pos, "kind": payment["transaction_type"],
                "amount": payment["amount"], "payment_method_id": payment["payment_method_id"],
            })
    return datasets


def load_table(connection: Connection, table: Table, rows: Iterable[dict[str, Any]]) -> int:
    """Insert rows in batches and skip existing primary keys.

    Args:
        connection: Connection in the import transaction.
        table: Destination PostgreSQL table.
        rows: Insert-ready column values for each source record.

    Returns:
        The number of input rows processed, including skipped conflicts.

    Raises:
        SQLAlchemyError: If the insert fails.
    """
    iterator = iter(rows)
    count = 0
    while batch := list(islice(iterator, 256)):
        connection.execute(insert(table).on_conflict_do_nothing(index_elements=table.primary_key.columns), batch)
        count += len(batch)
    return count


def persist_import(
    connection: Connection, document: dict[str, Any], chunks: list[dict[str, Any]],
    result: dict[str, dict[str, int]],
) -> None:
    """Record benchmark policy and import provenance in the platform schema.

    Insert policy, chunk, and source records with primary-key conflict handling.
    Append import runs for retail and Electronics. Bitext receives source
    metadata because this database import does not load its training records.

    Args:
        connection: Active import transaction.
        document: Source policy record with text, title, URL, revision, and checksum.
        chunks: Ordered source sections emitted by policy_records.
        result: Processed and destination counts by table, including the catalog.

    Raises:
        SQLAlchemyError: If database writes fail.
    """
    from backend.app.repositories.platform import create_resource
    from scripts.download_datasets import AMAZON, BITEXT

    organization = platform.BENCHMARK_ORG
    load_table(connection, platform.knowledge_document, [{
        "id": document["id"], "organization_id": organization, "title": document["title"],
        "body": document["content"], "provenance": {
            "url": document["source_url"], "revision": document["source_revision"], "sha256": document["checksum"],
        },
    }])
    load_table(connection, platform.knowledge_chunk, [
        {"id": f'{document["id"]}:{chunk["position"]}', "organization_id": organization,
         "document_id": document["id"], "body": chunk["content"],
         "metadata": {"section": chunk["section"], "checksum": chunk["checksum"]}} for chunk in chunks
    ])
    load_table(connection, platform.business_policy, [{
        "id": document["id"], "organization_id": organization, "document_id": document["id"],
        "name": document["title"], "version": document["source_revision"],
    }])
    for source_id, name, revision in (
        ("tau2-retail", "Tau2 Retail", TAU), ("bitext", "Bitext Retail", BITEXT),
        ("amazon-electronics", "Amazon Electronics", AMAZON),
    ):
        load_table(connection, platform.data_source, [{
            "id": source_id, "organization_id": organization, "name": name, "kind": "published_dataset",
            "provenance": {"revision": revision},
        }])
        if source_id == "bitext":
            continue
        counts = result[t.catalog.name] if source_id == "amazon-electronics" else {
            key: value for key, value in result.items() if key != t.catalog.name
        }
        create_resource(connection, platform.import_run, organization_id=organization,
                        source_id=source_id, status="committed", result=counts)


def run_import(limit: int = 10000) -> None:
    """Seed the retail, policy, and catalog tables and report the outcome.

    Serialize imports with a transaction-scoped PostgreSQL advisory lock.
    Reconcile benchmark customer addresses, mirror the policy into platform
    knowledge, and record import provenance. Check destination counts and
    references before committing. Write the outcome to import_results.json after commit or rollback.

    Args:
        limit: Number of distinct Electronics products to import. Zero uses all shards.

    Raises:
        ValueError: If source verification or transformation fails before import.
        RuntimeError: If database configuration is missing or a transaction-stage
            error is reported as a rollback.
        OSError: If a required source or the report cannot be read or written.
    """
    for source in SOURCES:
        verify(source)
    db = load_retail()
    quality = retail_quality(db)
    datasets = cast(dict[Table, Iterable[dict[str, Any]]], retail_rows(db))
    document, chunks = policy_records()
    datasets.update({t.policy_document: [document], t.policy_chunk: chunks, t.catalog: catalog_rows(limit)})
    engine = connect()
    result = {}
    active_table = None
    try:
        with engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(8291101)"))
            for table, rows in datasets.items():
                active_table = table.name
                source_count = load_table(connection, table, rows)
                destination_query = select(func.count()).select_from(table)
                if table is t.customer:
                    destination_query = destination_query.where(table.c.organization_id == platform.BENCHMARK_ORG)
                destination = cast(int, connection.scalar(destination_query))
                if destination < source_count:
                    raise ValueError(f"{table.name}: only {destination} rows for {source_count} source rows")
                result[table.name] = {"source": source_count, "destination": destination}
            connection.execute(text("""
                INSERT INTO customer_address (customer_id, address)
                SELECT id, address FROM customer WHERE organization_id = 'tau2-retail'
                ON CONFLICT (customer_id) DO NOTHING
            """))
            active_table = "platform_import_metadata"
            persist_import(connection, document, chunks, result)
            written = connection.scalar(select(func.count()).select_from(t.audit))
            for name, counts in result.items():
                if counts["source"] != counts["destination"] and name != t.catalog.name and not written:
                    raise ValueError(f"Unexpected baseline destination count for {name}")
            orphans = connection.scalar(text("""
                SELECT count(*) FROM order_item i
                LEFT JOIN variant v ON (v.product_id, v.id) = (i.product_id, i.item_id)
                LEFT JOIN retail_order o ON o.id = i.order_id
                WHERE v.id IS NULL OR o.id IS NULL
            """))
            if orphans:
                raise ValueError(f"{orphans} orphaned order items")
            ownership_mismatches = connection.scalar(text("""
                SELECT count(*) FROM payment_transaction tx
                JOIN retail_order o ON o.id = tx.order_id
                JOIN payment_method m ON m.id = tx.payment_method_id
                WHERE m.customer_id <> o.customer_id
            """))
            if ownership_mismatches:
                raise ValueError(f"{ownership_mismatches} payment transactions use another customer's method")
            missing_customers = connection.scalar(text("""
                SELECT count(*) FROM retail_order o LEFT JOIN customer c ON c.id = o.customer_id
                WHERE c.id IS NULL
            """))
            if missing_customers:
                raise ValueError(f"{missing_customers} orders reference missing customers")
    except Exception as error:
        # Database errors can include bound data. Report the SQLSTATE without those parameters.
        original = getattr(error, "orig", None)
        reason = str(error) if original is None else (original.diag.message_primary or type(original).__name__)
        write_json(REPORTS / "import_results.json", {
            "status": "rolled_back", "table": active_table, "reason": reason,
            "sqlstate": getattr(original, "sqlstate", None),
        })
        raise RuntimeError(f"Import rolled back at {active_table}: {reason}") from None
    write_json(REPORTS / "import_results.json", {
        "status": "committed", "tables": result, "source_relationships": quality["relationships"],
        "destination_orphaned_order_items": orphans,
        "destination_payment_ownership_mismatches": ownership_mismatches,
        "destination_orders_missing_customer": missing_customers,
    })
