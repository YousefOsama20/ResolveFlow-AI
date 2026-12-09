"""Create LangGraph-compatible tools with tenant context bound by the caller."""

from langchain_core.tools import StructuredTool
from sqlalchemy.engine import Engine

from backend.app.schemas.knowledge import RetrievalQuery
from backend.app.services.embeddings import EmbeddingProvider
from backend.app.services.knowledge import retrieve


def knowledge_tools(
    engine: Engine, provider: EmbeddingProvider, organization_id: str,
) -> list[StructuredTool]:
    """Build policy and catalog retrieval tools for an authenticated agent run.

    Args:
        engine: PostgreSQL engine for tool invocations.
        provider: Embedding provider used by hybrid search.
        organization_id: Tenant verified by the calling application.

    Returns:
        Structured tools accepted by a LangGraph tool node. The policy
        tool captures tenant context outside model-controlled arguments.

    Raises:
        ValueError: If the caller did not supply a tenant ID.
    """
    if not organization_id:
        raise ValueError("An authenticated organization is required")

    def policy(query: str) -> dict[str, object]:
        """Find cited business policy evidence for the current organization."""
        with engine.connect() as db:
            return retrieve(db, RetrievalQuery(query=query), "policy",
                            organization_id=organization_id, provider=provider).model_dump(mode="json")

    def catalog(query: str, category: str | None = None) -> dict[str, object]:
        """Find cited descriptions and specifications from the historical catalog."""
        with engine.connect() as db:
            return retrieve(db, RetrievalQuery(query=query, category=category), "catalog",
                            provider=provider).model_dump(mode="json")

    return [
        StructuredTool.from_function(policy, name="retrieve_policy"),
        StructuredTool.from_function(catalog, name="retrieve_catalog"),
    ]
