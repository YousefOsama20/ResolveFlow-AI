"""Define the PostgreSQL schema for retail data, external catalog records, and action audits."""

from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import registry
from sqlalchemy.schema import SchemaItem

mapper = registry()
metadata = mapper.metadata


def table(name: str, *columns: SchemaItem) -> Table:
    """Register the named table and its columns or constraints in shared metadata."""
    return Table(name, metadata, *columns)


def text(name: str, **options: Any) -> Column[str]:
    """Create a required string column with the supplied SQLAlchemy options."""
    return Column(name, String, nullable=False, **options)


def json_column(name: str) -> Column[Any]:
    """Create a required PostgreSQL JSONB column with the given name."""
    return Column(name, JSONB, nullable=False)


def index_position() -> Column[int]:
    """Create the position component of an ordered child row's primary key."""
    return Column("position", Integer, primary_key=True)


def money(name: str) -> Column[Decimal]:
    """Create a required decimal column for a monetary amount."""
    return Column(name, Numeric, nullable=False)


def order_fk() -> Column[str]:
    """Create an order foreign key that also participates in the primary key."""
    return Column("order_id", String, ForeignKey("retail_order.id"), primary_key=True)


customer = table(
    "customer", text("id", primary_key=True), text("email", index=True),
    json_column("name"), json_column("address"), json_column("source_order_ids"), text("source_revision"),
    Column("organization_id", String, ForeignKey("organization.id", name="fk_customer_organization"),
           nullable=False, server_default="tau2-retail", index=True),
    UniqueConstraint("organization_id", "id", name="uq_customer_organization_id"),
)
payment_method = table(
    "payment_method", Column("customer_id", String, ForeignKey("customer.id"), primary_key=True),
    text("id", primary_key=True), text("kind"), json_column("details"),
    UniqueConstraint("id", name="uq_payment_method_source_id"),
)
product = table("product", text("id", primary_key=True), text("name"), text("source_revision"))
variant = table(
    "variant", text("id", primary_key=True),
    Column("product_id", String, ForeignKey("product.id"), nullable=False),
    json_column("options"), Column("available", Boolean, nullable=False), money("price"),
    UniqueConstraint("product_id", "id"), CheckConstraint("price >= 0", name="variant_price_nonnegative"),
)
order = table(
    "retail_order", text("id", primary_key=True),
    Column("customer_id", String, ForeignKey("customer.id"), nullable=False, index=True),
    text("status"), json_column("address"), json_column("action_details"), text("source_revision"),
    CheckConstraint(
        "status IN ('pending','processed','delivered','cancelled','pending (item modified)',"
        "'return requested','exchange requested')", name="retail_order_status",
    ),
)
order_item = table(
    "order_item", order_fk(), index_position(), text("product_id"), text("item_id"), text("name"),
    money("price"), json_column("options"),
    ForeignKeyConstraint(["product_id", "item_id"], ["variant.product_id", "variant.id"]),
    CheckConstraint("price >= 0", name="order_item_price_nonnegative"),
)
fulfillment = table("fulfillment", order_fk(), index_position(), json_column("tracking_ids"), json_column("item_ids"))
payment_transaction = table(
    "payment_transaction", order_fk(), index_position(),
    text("kind"), money("amount"),
    Column("payment_method_id", String, ForeignKey("payment_method.id", name="fk_payment_history_method"), nullable=False),
    CheckConstraint("kind IN ('payment', 'refund')", name="payment_transaction_kind"),
    CheckConstraint("amount >= 0", name="payment_transaction_amount_nonnegative"),
)
catalog = table(
    "external_catalog_product", text("id", primary_key=True), Column("title", Text),
    Column("price", Numeric), Column("average_rating", Numeric), Column("rating_count", Integer),
    json_column("payload"), text("source_revision"), text("source_file"),
    Column("search_vector", TSVECTOR, Computed(
        "to_tsvector('simple'::regconfig, coalesce(title, '') || ' ' || "
        "coalesce(payload->>'main_category', '') || ' ' || coalesce(payload->>'store', '') || ' ' || "
        "coalesce(payload->>'features', '') || ' ' || coalesce(payload->>'description', ''))",
        persisted=True,
    )),
    Index("ix_external_catalog_search", "search_vector", postgresql_using="gin"),
)
policy_document = table(
    "policy_document", text("id", primary_key=True), text("title"), Column("content", Text, nullable=False),
    text("source_url"), text("source_revision"), text("checksum"),
)
policy_chunk = table(
    "policy_chunk", Column("document_id", String, ForeignKey("policy_document.id"), primary_key=True),
    index_position(), Column("content", Text, nullable=False), json_column("section"), text("checksum"),
)
audit = table(
    "business_action", Column("customer_id", String, ForeignKey("customer.id"), primary_key=True),
    text("idempotency_key", primary_key=True), text("action"), text("target"),
    text("request_digest"), json_column("result"),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
)
