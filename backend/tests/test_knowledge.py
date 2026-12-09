"""Verify evidence extraction, revision retention, and tenant-scoped retrieval."""

from collections.abc import Sequence
from typing import Literal

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.engine import Engine

from backend.app.models import knowledge as rag
from backend.app.models import platform
from backend.app.repositories.knowledge import refresh_evidence, search_evidence
from backend.app.services.knowledge_ingestion import (
    CATALOG_CHUNK_SIZE,
    catalog_evidence,
)
from backend.tests.test_phase1 import postgres  # noqa: F401 - reuse isolated database fixture


def test_catalog_evidence_retains_citation_and_excludes_transaction_fields() -> None:
    """Verify deterministic chunk IDs and extraction of descriptive fields."""
    source = {
        "id": "fixture-asin", "title": "USB adapter", "source_revision": "example-revision",
        "source_file": "fixture.parquet", "price": 42,
        "payload": {
            "description": ["Compact adapter"], "features": ["USB " * 650],
            "details": '{"Manufacturer":"Example","Price":"42","Stock":"available"}',
            "main_category": "Electronics",
        },
    }
    chunks = catalog_evidence(source)
    assert len(chunks) > 3
    assert chunks == catalog_evidence(source)
    assert all(0 < len(item["body"]) <= CATALOG_CHUNK_SIZE for item in chunks)
    assert {item["section"] for item in chunks} == {"Description", "Features", "Specifications"}
    assert all(item["source_id"] == "fixture-asin" and item["organization_id"] is None for item in chunks)
    assert all(item["source_url"].endswith("/example-revision/raw_meta_Electronics/fixture.parquet") for item in chunks)
    assert [item["body"] for item in chunks if item["section"] == "Specifications"] == ["Manufacturer: Example"]


def test_policy_search_is_tenant_scoped_and_keeps_revisions(postgres: tuple[Engine, object]) -> None:  # noqa: F811
    """Verify identical refreshes reuse IDs and revised evidence replaces the active result.

    Args:
        postgres: Migrated database fixture isolated from operational records.
    """
    engine, _ = postgres
    with engine.begin() as db:
        db.execute(platform.organization.insert(), [
            {"id": "rag-alpha", "name": "Alpha"}, {"id": "rag-beta", "name": "Beta"},
        ])
        db.execute(platform.knowledge_document.insert(), [
            {"id": "policy-a", "organization_id": "rag-alpha", "title": "Returns", "body": "Returns",
             "provenance": {"revision": "v1", "url": "https://example.com/policy-alpha/v1"}},
            {"id": "policy-b", "organization_id": "rag-beta", "title": "Returns", "body": "Returns",
             "provenance": {"revision": "v1", "url": "https://example.com/policy-beta/v1"}},
        ])
        db.execute(platform.knowledge_chunk.insert(), [
            {"id": "chunk-a", "organization_id": "rag-alpha", "document_id": "policy-a",
             "body": "Return instructions for Alpha", "metadata": {"section": ["Policy", "Returns"]}},
            {"id": "chunk-b", "organization_id": "rag-beta", "document_id": "policy-b",
             "body": "Return instructions for Beta", "metadata": {"section": ["Policy", "Returns"]}},
        ])
        assert refresh_evidence(db, "policy", "rag-alpha") == 1
        assert refresh_evidence(db, "policy", "rag-beta") == 1
        first = search_evidence(db, "return", "policy", organization_id="rag-alpha")
        assert len(first) == 1 and first[0]["source_id"] == "chunk-a"
        assert refresh_evidence(db, "policy", "rag-alpha") == 1
        assert search_evidence(db, "return", "policy", organization_id="rag-alpha")[0]["id"] == first[0]["id"]
        assert search_evidence(db, "Beta", "policy", organization_id="rag-alpha") == []
        db.execute(update(platform.knowledge_document).filter_by(id="policy-a").values(
            provenance={"revision": "v2", "url": "https://example.com/policy-alpha/v2"},
        ))
        assert refresh_evidence(db, "policy", "rag-alpha") == 1
        current = search_evidence(db, "return", "policy", organization_id="rag-alpha")
        assert len(current) == 1 and current[0]["revision"] == "v2"
        assert db.scalar(select(func.count()).select_from(rag.evidence).filter_by(organization_id="rag-alpha")) == 2

class FixtureEmbedder:
    """Supply one deterministic vector for database and tool tests."""

    model_id = "test-e5"

    def encode(self, texts: Sequence[str], purpose: Literal["query", "passage"]) -> list[list[float]]:
        """Return a fixed unit vector for each supplied input."""
        return [[1.0] + [0.0] * 383 for _ in texts]


def test_vector_and_hybrid_retrieval_scope(postgres: tuple[Engine, object], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """Exercise vector search, fusion, filter enforcement, and tenant-bound tools."""
    from fastapi.testclient import TestClient

    from backend.app.api.v1.endpoints import knowledge as api
    from backend.app.main import app
    from backend.app.repositories.embeddings import save_embeddings
    from backend.app.schemas.knowledge import RetrievalQuery
    from backend.app.services.knowledge import retrieve
    from backend.app.services.knowledge_tools import knowledge_tools

    engine, _ = postgres
    provider = FixtureEmbedder()
    positive = [1.0] + [0.0] * 383
    negative = [-1.0] + [0.0] * 383
    with engine.begin() as db:
        db.execute(platform.organization.insert(), [
            {"id": "vector-a", "name": "A"}, {"id": "vector-b", "name": "B"},
        ])
        records = [
            ("vector-policy-a", "policy", "vector-a", None, True),
            ("vector-policy-b", "policy", "vector-b", None, True),
            ("vector-obsolete", "policy", "vector-a", None, False),
            ("vector-catalog-a", "catalog", None, "Electronics", True),
            ("vector-catalog-b", "catalog", None, "Other", True),
        ]
        db.execute(rag.evidence.insert(), [
            {"id": key, "kind": kind, "organization_id": tenant, "source_id": key, "revision": "test-v1",
             "source_url": "https://example.com/source", "section": "Returns", "category": category,
             "position": 0, "title": "Headphones", "body": "Return headphones", "active": active}
            for key, kind, tenant, category, active in records
        ])
        save_embeddings(db, provider.model_id, [(row[0], positive) for row in records])
        save_embeddings(db, "other-model", [("vector-policy-a", negative)])
        for mode in ("keyword", "semantic", "hybrid"):
            result = retrieve(db, RetrievalQuery(query="headphones", mode=mode), "policy",
                              organization_id="vector-a", provider=provider)
            assert [hit.id for hit in result.hits] == ["vector-policy-a"]
            assert result.hits[0].source_url == "https://example.com/source"
        result = retrieve(db, RetrievalQuery(query="headphones", revision="missing"), "catalog", provider=provider)
        assert result.insufficient_evidence
    tools = knowledge_tools(engine, provider, "vector-a")
    assert "organization_id" not in tools[0].args
    assert [hit["id"] for hit in tools[0].invoke({"query": "headphones"})["hits"]] == ["vector-policy-a"]
    monkeypatch.setattr(api, "configured_provider", lambda: provider)
    with TestClient(app) as client:
        assert client.post("/api/v1/knowledge/policies/search", json={"query": "returns"},
                           headers={"X-Organization-ID": "vector-b"}).status_code == 401
        response = client.post("/api/v1/knowledge/catalog/search", json={
            "query": "headphones", "category": "Electronics",
        })
        assert response.status_code == 200, response.text
        assert [hit["id"] for hit in response.json()["hits"]] == ["vector-catalog-a"]
