"""Track conversation assignment and persist recent agent turns."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "78b981df3606"
down_revision = "c231ee45f7c8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add state to existing conversations and create tenant-scoped turn storage."""
    op.add_column("conversation", sa.Column("status", sa.String(), nullable=False, server_default="ACTIVE"))
    op.add_column("conversation", sa.Column("assigned_to", sa.String()))
    op.add_column("conversation", sa.Column("handoff_reason", sa.Text()))
    op.create_check_constraint(
        "conversation_status", "conversation",
        "status IN ('ACTIVE','WAITING_FOR_CUSTOMER','WAITING_FOR_CONFIRMATION',"
        "'WAITING_FOR_APPROVAL','HUMAN_ASSIGNED','RESOLVED','CLOSED')",
    )
    op.create_foreign_key(
        "conversation_assignee_fk", "conversation", "organization_member",
        ["organization_id", "assigned_to"], ["organization_id", "user_id"],
    )
    op.create_table(
        "agent_conversation_turn",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("organization_id", sa.String(), sa.ForeignKey("organization.id"), nullable=False),
        sa.Column("conversation_id", sa.String(), nullable=False),
        sa.Column("execution_id", sa.String(), nullable=False, unique=True),
        sa.Column("verified_customer_id", sa.String()),
        sa.Column("customer_message", sa.Text(), nullable=False),
        sa.Column("result", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("organization_id", "id"),
        sa.ForeignKeyConstraint(
            ["organization_id", "conversation_id"], ["conversation.organization_id", "conversation.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "execution_id"], ["agent_execution.organization_id", "agent_execution.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "verified_customer_id"], ["customer.organization_id", "customer.id"],
        ),
    )
    op.create_index("ix_agent_conversation_turn_organization_id", "agent_conversation_turn", ["organization_id"])
    op.create_index(
        "ix_agent_turn_recent", "agent_conversation_turn", ["organization_id", "conversation_id", "created_at", "id"],
    )


def downgrade() -> None:
    """Remove agent memory and conversation state columns."""
    op.drop_table("agent_conversation_turn")
    op.drop_constraint("conversation_assignee_fk", "conversation", type_="foreignkey")
    op.drop_constraint("conversation_status", "conversation", type_="check")
    op.drop_column("conversation", "handoff_reason")
    op.drop_column("conversation", "assigned_to")
    op.drop_column("conversation", "status")
