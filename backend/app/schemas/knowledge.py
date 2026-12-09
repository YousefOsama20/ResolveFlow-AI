"""Validate knowledge retrieval requests and citation-bearing results."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.services.knowledge_ingestion import EvidenceKind

RetrievalMode = Literal["keyword", "semantic", "hybrid"]


class RetrievalQuery(BaseModel):
    """Describe search input and optional evidence metadata filters."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: str = Field(min_length=1, max_length=500)
    mode: RetrievalMode = "hybrid"
    limit: int = Field(default=5, ge=1, le=20)
    category: str | None = Field(default=None, min_length=1, max_length=200)
    source_id: str | None = Field(default=None, min_length=1, max_length=200)
    revision: str | None = Field(default=None, min_length=1, max_length=200)


class EvidenceHit(BaseModel):
    """Return a ranked evidence chunk and the information needed to cite it."""

    id: str
    kind: EvidenceKind
    source_id: str
    revision: str
    source_url: str
    section: str
    category: str | None
    position: int
    title: str
    body: str
    score: float


class RetrievalResult(BaseModel):
    """Report candidate evidence or an explicit insufficient-evidence state."""

    mode: RetrievalMode
    hits: list[EvidenceHit]
    insufficient_evidence: bool
