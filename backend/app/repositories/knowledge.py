"""Ingest and find scoped policy and catalog evidence in PostgreSQL."""

from collections.abc import Generator
from itertools import islice
from typing import Any

from sqlalchemy import func, literal_column, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection, RowMapping

from backend.app.models.knowledge import evidence
from backend.app.models.platform import knowledge_chunk, knowledge_document
from backend.app.models.tables import catalog
from backend.app.services.knowledge_ingestion import (
    EvidenceKind,
    EvidenceRow,
    catalog_evidence,
    policy_evidence,
)


def scope_filters(kind: EvidenceKind, organization_id: str | None) -> dict[str, Any]:
    """Resolve an explicit tenant policy scope or the public catalog scope."""
    if kind == "policy" and organization_id:
        return {"kind": kind, "organization_id": organization_id}
    if kind == "catalog" and organization_id is None:
        return {"kind": kind, "organization_id": None}
    raise ValueError("Policy evidence requires an organization and catalog evidence is public")


def evidence_rows(db: Connection, kind: EvidenceKind, organization_id: str | None) -> Generator[EvidenceRow, None, None]:
    """Yield normalized evidence from the source tables in bounded batches."""
    if kind == "catalog":
        statement = select(
            catalog.c.id, catalog.c.title, catalog.c.payload, catalog.c.source_revision, catalog.c.source_file,
        ).order_by(catalog.c.id)
        with db.execute(statement.execution_options(yield_per=250)) as result:
            for row in result.mappings():
                yield from catalog_evidence(dict(row))
    else:
        statement = (
            select(knowledge_chunk.c.id.label("chunk_id"), knowledge_chunk.c.organization_id,
                   knowledge_chunk.c.body, knowledge_chunk.c.metadata,
                   knowledge_document.c.title, knowledge_document.c.provenance)
            .join(knowledge_document)
            .where(knowledge_chunk.c.organization_id == organization_id)
            .order_by(knowledge_chunk.c.id)
        )
        with db.execute(statement.execution_options(yield_per=250)) as result:
            for row in result.mappings():
                yield policy_evidence(dict(row))


def refresh_evidence(db: Connection, kind: EvidenceKind, organization_id: str | None = None) -> int:
    """Refresh one source scope while retaining earlier evidence versions.

    Args:
        db: Connection in a caller-owned transaction. Source reads, writes,
            and visibility changes share this transaction.
        kind: Policy or catalog evidence to refresh.
        organization_id: Verified organization for policy ingestion.

    Returns:
        Count of chunks in the refreshed source. A repeated import of the
        same source preserves evidence IDs.

    Raises:
        ValueError: If the requested scope is invalid or has no usable input.
        SQLAlchemyError: If source reads or evidence writes fail.
    """
    filters = scope_filters(kind, organization_id)
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:scope))"),
               {"scope": f"knowledge:{kind}:{organization_id or ''}"})
    db.execute(update(evidence).filter_by(**filters, active=True).values(active=False))
    rows = evidence_rows(db, kind, organization_id)
    count = 0
    try:
        while batch := list(islice(rows, 250)):
            statement = insert(evidence).on_conflict_do_update(index_elements=["id"], set_={"active": True})
            db.execute(statement, batch)
            count += len(batch)
    finally:
        rows.close()
    if not count:
        raise ValueError("No source evidence found in the requested scope")
    return count


def search_evidence(
    db: Connection, query: str, kind: EvidenceKind, *, organization_id: str | None = None,
    category: str | None = None, limit: int = 5,
    source_id: str | None = None, revision: str | None = None,
) -> list[RowMapping]:
    """Find ranked keyword evidence with explicit source and tenant filtering.

    Args:
        db: Connection used to query the evidence index.
        query: Plain-language keywords or a PostgreSQL web-search expression.
        kind: Policy or catalog evidence to search.
        organization_id: Organization from the authenticated caller for policy
            searches. Catalog searches use the public scope.
        category: Optional exact catalog category.
        limit: Maximum result count, from one through 50.
        source_id: Exact source identifier, such as a parent ASIN.
        revision: Exact pinned source revision.

    Returns:
        Ranked evidence rows with their source IDs, revisions, and citation
        URLs. An empty list means there was no keyword match.

    Raises:
        ValueError: If the scope, category, limit, or query is invalid.
    """
    filters = scope_filters(kind, organization_id)
    if not query.strip() or len(query) > 500 or not 1 <= limit <= 50:
        raise ValueError("Expected a query of 1 to 500 characters and a limit of 1 to 50")
    if category is not None:
        if kind != "catalog":
            raise ValueError("Category filtering applies to catalog evidence")
        filters["category"] = category
    if source_id is not None:
        filters["source_id"] = source_id
    if revision is not None:
        filters["revision"] = revision
    keywords = func.websearch_to_tsquery(literal_column("'simple'::regconfig"), query)
    rank = func.ts_rank(evidence.c.keywords, keywords).label("score")
    statement = (
        select(*(column for column in evidence.c if column.key not in {"keywords", "active"}), rank)
        .filter_by(**filters, active=True).where(evidence.c.keywords.op("@@")(keywords))
        .order_by(rank.desc(), evidence.c.id).limit(limit)
    )
    return list(db.execute(statement).mappings())
