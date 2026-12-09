"""Expose shared catalog retrieval and organization-authorized policy retrieval."""

from fastapi import APIRouter, HTTPException
from sqlalchemy.engine import Connection

from backend.app.api.v1.endpoints.platform import Actor
from backend.app.api.v1.endpoints.retail import DB
from backend.app.schemas.knowledge import RetrievalQuery, RetrievalResult
from backend.app.services.embeddings import configured_provider
from backend.app.services.knowledge import retrieve
from backend.app.services.knowledge_ingestion import EvidenceKind

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


def search_request(
    db: Connection, payload: RetrievalQuery, kind: EvidenceKind, organization_id: str | None = None,
) -> RetrievalResult:
    """Translate a validated search request and handle missing provider configuration.

    Args:
        db: Request database connection.
        payload: Search mode, query and metadata filters.
        kind: Policy or catalog evidence scope.
        organization_id: Organization verified by the platform actor dependency.

    Returns:
        Ranked evidence with citations and an insufficient-evidence flag.

    Raises:
        HTTPException: If a policy request supplies a catalog category, or the
            local semantic model is unavailable.
    """
    if kind == "policy" and payload.category is not None:
        raise HTTPException(422, "Category filtering applies to catalog evidence")
    try:
        provider = configured_provider() if payload.mode != "keyword" else None
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(503, "The local embedding model is unavailable") from exc
    return retrieve(db, payload, kind, organization_id=organization_id, provider=provider)


@router.post("/policies/search", response_model=RetrievalResult)
def policy_search(payload: RetrievalQuery, db: DB, current: Actor) -> RetrievalResult:
    """Retrieve policy evidence from the authenticated actor's organization."""
    return search_request(db, payload, "policy", current.organization_id)


@router.post("/catalog/search", response_model=RetrievalResult)
def catalog_search(payload: RetrievalQuery, db: DB) -> RetrievalResult:
    """Retrieve public evidence from the historical product catalog."""
    return search_request(db, payload, "catalog")
