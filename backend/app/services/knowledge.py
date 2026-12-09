"""Retrieve and rerank citation-bearing evidence for the next agent phase."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy.engine import Connection, RowMapping

from backend.app.repositories.embeddings import vector_search
from backend.app.repositories.knowledge import search_evidence
from backend.app.schemas.knowledge import EvidenceHit, RetrievalQuery, RetrievalResult
from backend.app.services.embeddings import EmbeddingProvider, valid_vector
from backend.app.services.knowledge_ingestion import EvidenceKind

# E5 cosine scores are typically concentrated in a positive range.
MIN_SEMANTIC_SIMILARITY = 0.72


def reciprocal_rank_fusion(*rankings: Sequence[RowMapping]) -> list[dict[str, Any]]:
    """Rerank candidates by their reciprocal ranks across the supplied lists.

    Args:
        rankings: Independently ordered keyword and semantic results.

    Returns:
        Deduplicated evidence rows ranked by fused score. Evidence ID
        breaks ties so repeated queries have stable ordering.
    """
    records: dict[str, dict[str, Any]] = {}
    scores: dict[str, float] = {}
    for ranking in rankings:
        for position, row in enumerate(ranking, 1):
            key = row["id"]
            records[key] = dict(row)
            scores[key] = scores.get(key, 0.0) + 1 / (60 + position)
    return [{**records[key], "score": scores[key]} for key in sorted(scores, key=lambda key: (-scores[key], key))]


def retrieve(
    db: Connection, request: RetrievalQuery, kind: EvidenceKind, *,
    organization_id: str | None = None, provider: EmbeddingProvider | None = None,
) -> RetrievalResult:
    """Retrieve keyword, semantic, or fused results in the supplied evidence scope.

    Args:
        db: Connection used for retrieval.
        request: Validated query, mode and metadata filters.
        kind: Tenant policy or public historical catalog evidence.
        organization_id: Trusted policy organization selected by the caller.
        provider: Query embedding provider for semantic and hybrid mode.

    Returns:
        Ranked evidence with citations and an explicit empty-result flag.

    Raises:
        ValueError: If metadata is invalid for the source, the provider is
            missing, or the provider returns an invalid query vector.
    """
    if kind == "policy" and request.category is not None:
        raise ValueError("Category filtering applies to catalog evidence")
    filters = {
        "organization_id": organization_id, "category": request.category,
        "source_id": request.source_id, "revision": request.revision,
        "limit": min(request.limit * 3, 50) if request.mode == "hybrid" else request.limit,
    }
    lexical = search_evidence(db, request.query, kind, **filters) if request.mode != "semantic" else []
    semantic = []
    if request.mode != "keyword":
        if provider is None:
            raise ValueError("An embedding provider is required for semantic search")
        vectors = provider.encode([request.query], "query")
        if len(vectors) != 1 or not valid_vector(vectors[0]):
            raise ValueError("Embedding provider returned an invalid query vector")
        semantic = [
            row for row in vector_search(db, provider.model_id, vectors[0], kind, **filters)
            if row["score"] >= MIN_SEMANTIC_SIMILARITY
        ]
    ordered = reciprocal_rank_fusion(lexical, semantic) if request.mode == "hybrid" else lexical or semantic
    hits = [EvidenceHit.model_validate(row) for row in ordered[:request.limit]]
    return RetrievalResult(mode=request.mode, hits=hits, insufficient_evidence=not hits)
