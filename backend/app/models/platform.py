"""Database tables for tenant-owned platform resources."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.schema import SchemaItem

from backend.app.models.tables import json_column, mapper, table, text

BENCHMARK_ORG = "tau2-retail"


def ref(
    name: str, target: str, *, nullable: bool = False, primary_key: bool = False, index: bool = False,
) -> Column[str]:
    """Build a string foreign-key column.

    Args:
        name: Local column name.
        target: Referenced table and column, such as organization.id.
        nullable: Whether the reference may be null.
        primary_key: Whether the column participates in the primary key.
        index: Whether to index the column.

    Returns:
        The configured SQLAlchemy column.
    """
    return Column(name, String, ForeignKey(target), nullable=nullable, primary_key=primary_key, index=index)


def created() -> Column[datetime]:
    """Define a required timezone-aware creation timestamp with a database default."""
    return Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now())


def scoped(name: str, *columns: SchemaItem) -> Table:
    """Register a table with standard tenant resource columns.

    Args:
        name: Table name in the shared metadata.
        *columns: Additional columns and constraints.

    Returns:
        The table with an ID, organization reference, timestamp, and tenant/ID uniqueness.
    """
    return table(name, text("id", primary_key=True), ref("organization_id", "organization.id", index=True),
                 *columns, created(), UniqueConstraint("organization_id", "id"))


def tenant_ref(name: str, target: str) -> ForeignKeyConstraint:
    """Build a composite foreign key from the local column to the target in the same organization."""
    return ForeignKeyConstraint(["organization_id", name], [f"{target}.organization_id", f"{target}.id"])


organization = table("organization", text("id", primary_key=True), text("name"), created())
user = table("platform_user", text("id", primary_key=True), text("email", unique=True),
             text("password_hash"), created())
member = table(
    "organization_member", ref("organization_id", "organization.id", primary_key=True),
    ref("user_id", "platform_user.id", primary_key=True), text("role"), created(),
    CheckConstraint("role IN ('owner','admin','agent','viewer')", name="organization_member_role"),
)
session = table("refresh_session", text("id", primary_key=True),
                ref("user_id", "platform_user.id", index=True), text("refresh_id"),
                Column("expires_at", DateTime(timezone=True), nullable=False), created())
customer_identity = scoped(
    "customer_identity", text("customer_id", unique=True), ref("user_id", "platform_user.id"),
    text("verified_by"), tenant_ref("customer_id", "customer"),
    UniqueConstraint("organization_id", "user_id"),
    ForeignKeyConstraint(["organization_id", "verified_by"],
                         ["organization_member.organization_id", "organization_member.user_id"]),
)
customer_address = table("customer_address", ref("customer_id", "customer.id", primary_key=True),
                         json_column("address"))
return_request = table("return_request", ref("order_id", "retail_order.id", primary_key=True),
                       json_column("details"), created())
exchange_request = table("exchange_request", ref("order_id", "retail_order.id", primary_key=True),
                         json_column("details"), created())
conversation = scoped(
    "conversation", Column("customer_id", String), text("created_by"), text("subject"),
    Column("status", String, nullable=False, server_default="ACTIVE"),
    Column("assigned_to", String), Column("handoff_reason", Text),
    CheckConstraint(
        "status IN ('ACTIVE','WAITING_FOR_CUSTOMER','WAITING_FOR_CONFIRMATION',"
        "'WAITING_FOR_APPROVAL','HUMAN_ASSIGNED','RESOLVED','CLOSED')",
        name="conversation_status",
    ),
    ForeignKeyConstraint(["organization_id", "assigned_to"],
                         ["organization_member.organization_id", "organization_member.user_id"],
                         name="conversation_assignee_fk"),
    tenant_ref("customer_id", "customer"),
    ForeignKeyConstraint(["organization_id", "created_by"],
                         ["organization_member.organization_id", "organization_member.user_id"]),
)
message = scoped(
    "message", text("conversation_id", index=True), text("author_id"), Column("body", Text, nullable=False),
    tenant_ref("conversation_id", "conversation"),
    ForeignKeyConstraint(["organization_id", "author_id"],
                         ["organization_member.organization_id", "organization_member.user_id"]),
)
conversation_summary = scoped("conversation_summary", text("conversation_id", index=True),
                               Column("body", Text, nullable=False), tenant_ref("conversation_id", "conversation"))
ticket = scoped(
    "support_ticket", Column("conversation_id", String), Column("customer_id", String),
    text("created_by"), text("subject"), text("status"), Column("description", Text, nullable=False),
    tenant_ref("conversation_id", "conversation"), tenant_ref("customer_id", "customer"),
    ForeignKeyConstraint(["organization_id", "created_by"],
                         ["organization_member.organization_id", "organization_member.user_id"]),
    CheckConstraint("status IN ('open','pending','resolved','closed')", name="support_ticket_status"),
)
handoff = scoped("human_handoff", text("ticket_id", index=True), text("reason"), text("status"),
                 tenant_ref("ticket_id", "support_ticket"))
knowledge_document = scoped("knowledge_document", text("title"), Column("body", Text, nullable=False),
                            json_column("provenance"))
knowledge_chunk = scoped("knowledge_chunk", text("document_id", index=True), Column("body", Text, nullable=False),
                         json_column("metadata"), tenant_ref("document_id", "knowledge_document"))
business_policy = scoped("business_policy", text("document_id"), text("name"), text("version"),
                         tenant_ref("document_id", "knowledge_document"))
agent_configuration = scoped("agent_configuration", text("name"), json_column("settings"))
agent_execution = scoped("agent_execution", text("configuration_id", index=True), Column("conversation_id", String),
                         text("status"), tenant_ref("configuration_id", "agent_configuration"),
                         tenant_ref("conversation_id", "conversation"))
agent_turn = scoped(
    "agent_conversation_turn", text("conversation_id"), text("execution_id", unique=True),
    Column("verified_customer_id", String), Column("customer_message", Text, nullable=False),
    json_column("result"), tenant_ref("conversation_id", "conversation"),
    tenant_ref("execution_id", "agent_execution"), tenant_ref("verified_customer_id", "customer"),
)
Index("ix_agent_turn_recent", agent_turn.c.organization_id, agent_turn.c.conversation_id,
      agent_turn.c.created_at, agent_turn.c.id)
tool_call = scoped("tool_call", text("execution_id", index=True), text("name"), text("status"),
                   json_column("arguments"), json_column("result"), tenant_ref("execution_id", "agent_execution"))
approval = table("approval_request", text("id", primary_key=True), ref("customer_id", "customer.id", index=True),
                 text("target"), text("request_digest"),
                 Column("expires_at", DateTime(timezone=True), nullable=False),
                 Column("consumed_at", DateTime(timezone=True)), created())
audit_log = scoped("audit_log", ref("actor_id", "platform_user.id"), text("action"), text("resource"),
                   json_column("details"))
data_source = scoped("data_source", text("name"), text("kind"), json_column("provenance"))
import_run = scoped("import_run", text("source_id", index=True), text("status"), json_column("result"),
                    tenant_ref("source_id", "data_source"))
integration_configuration = scoped("integration_configuration", text("source_id"), text("secret_reference"),
                                   json_column("settings"), tenant_ref("source_id", "data_source"))


@mapper.mapped
class UserAccount:
    """ORM representation of a registered platform account."""

    __table__ = user

    if TYPE_CHECKING:
        id: str
        password_hash: str
