"""Store versioned evidence for tenant policies and the shared catalog."""

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR

from backend.app.models.tables import table, text

evidence = table(
    "knowledge_evidence",
    text("id", primary_key=True),
    text("kind"),
    Column("organization_id", String, ForeignKey("organization.id")),
    text("source_id"),
    text("revision"),
    text("source_url"),
    text("section"),
    Column("category", String),
    Column("position", Integer, nullable=False),
    text("title"),
    Column("body", Text, nullable=False),
    Column("active", Boolean, nullable=False),
    Column("keywords", TSVECTOR, Computed(
        "to_tsvector('simple'::regconfig, title || ' ' || section || ' ' || body)", persisted=True,
    )),
    CheckConstraint(
        "(kind = 'policy' AND organization_id IS NOT NULL) OR "
        "(kind = 'catalog' AND organization_id IS NULL)",
        name="knowledge_evidence_scope",
    ),
    Index("ix_knowledge_evidence_scope", "kind", "organization_id", "active"),
    Index("ix_knowledge_evidence_keywords", "keywords", postgresql_using="gin"),
)


EMBEDDING_DIMENSIONS = 384
embedding = table(
    "knowledge_embedding",
    Column("evidence_id", String, ForeignKey("knowledge_evidence.id", ondelete="CASCADE"), primary_key=True),
    text("model_id", primary_key=True),
    Column("vector", VECTOR(EMBEDDING_DIMENSIONS), nullable=False),
    Index("ix_knowledge_embedding_model", "model_id"),
)
