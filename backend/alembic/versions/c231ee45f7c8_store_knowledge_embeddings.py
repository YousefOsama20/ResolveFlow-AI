"""Store model-specific knowledge vectors in PostgreSQL."""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR

revision = "c231ee45f7c8"
down_revision = "604e199f61ec"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the pgvector evidence table and model lookup index."""
    op.create_table(
        "knowledge_embedding",
        sa.Column("evidence_id", sa.String(), nullable=False),
        sa.Column("model_id", sa.String(), nullable=False),
        sa.Column("vector", VECTOR(384), nullable=False),
        sa.ForeignKeyConstraint(["evidence_id"], ["knowledge_evidence.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("evidence_id", "model_id"),
    )
    op.create_index("ix_knowledge_embedding_model", "knowledge_embedding", ["model_id"])


def downgrade() -> None:
    """Remove the vector table while retaining all original evidence."""
    op.drop_table("knowledge_embedding")
