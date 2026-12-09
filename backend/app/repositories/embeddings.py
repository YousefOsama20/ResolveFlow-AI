"""Store and query embeddings for active evidence revisions."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection, RowMapping

from backend.app.models.knowledge import embedding, evidence
from backend.app.repositories.knowledge import scope_filters
from backend.app.services.knowledge_ingestion import EvidenceKind


def pending_evidence(db: Connection, model_id: str, limit: int, after: str = "",
                     kind: EvidenceKind | None = None) -> list[RowMapping]:
    """Return an ordered batch of active chunks missing the selected model's vector."""
    exists = select(embedding.c.evidence_id).where(
        embedding.c.evidence_id == evidence.c.id, embedding.c.model_id == model_id,
    ).exists()
    query = select(evidence.c.id, evidence.c.title, evidence.c.section, evidence.c.body).where(
        evidence.c.active.is_(True), evidence.c.id > after, ~exists,
    ).order_by(evidence.c.id).limit(limit)
    if kind is not None:
        query = query.where(evidence.c.kind == kind)
    return list(db.execute(query).mappings())


def save_embeddings(db: Connection, model_id: str, records: Sequence[tuple[str, list[float]]]) -> None:
    """Insert one batch of evidence vectors, ignoring already processed IDs."""
    statement = insert(embedding).on_conflict_do_nothing(index_elements=["evidence_id", "model_id"])
    db.execute(statement, [
        {"evidence_id": evidence_id, "model_id": model_id, "vector": vector}
        for evidence_id, vector in records
    ])


def vector_search(
    db: Connection, model_id: str, vector: list[float], kind: EvidenceKind, *,
    organization_id: str | None, category: str | None, limit: int,
    source_id: str | None = None, revision: str | None = None,
) -> list[RowMapping]:
    """Rank active, scoped evidence by exact cosine similarity.

    Args:
        db: Connection used for the search.
        model_id: The model revision and preprocessing used for the query.
        vector: Validated query vector in that model's embedding space.
        kind: Tenant policy or public catalog scope.
        organization_id: Trusted policy tenant ID or None for the public catalog.
        category: Optional exact product category.
        limit: Maximum number of results.
        source_id: Exact source identifier.
        revision: Exact pinned revision.

    Returns:
        Evidence citations and cosine similarity scores, highest first.
    """
    filters: dict[str, Any] = scope_filters(kind, organization_id)
    if category is not None:
        filters["category"] = category
    if source_id is not None:
        filters["source_id"] = source_id
    if revision is not None:
        filters["revision"] = revision
    distance = embedding.c.vector.cosine_distance(vector)
    statement = (
        select(*(column for column in evidence.c if column.key not in {"keywords", "active"}),
               (1 - distance).label("score"))
        .select_from(evidence.join(embedding))
        .where(evidence.c.active.is_(True), *(evidence.c[key] == value for key, value in filters.items()))
        .where(embedding.c.model_id == model_id)
        .order_by(distance, evidence.c.id).limit(limit)
    )
    return list(db.execute(statement).mappings())
