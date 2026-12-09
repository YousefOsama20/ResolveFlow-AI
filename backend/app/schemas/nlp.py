"""Validated contracts for multilingual message analysis."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class ResolveFlowIntent(StrEnum):
    """Enumerate the application intents accepted in NLP predictions."""
    GENERAL_QUESTION = "GENERAL_QUESTION"
    PRODUCT_INQUIRY = "PRODUCT_INQUIRY"
    PRODUCT_RECOMMENDATION = "PRODUCT_RECOMMENDATION"
    PRODUCT_AVAILABILITY = "PRODUCT_AVAILABILITY"
    ORDER_TRACKING = "ORDER_TRACKING"
    ORDER_CANCELLATION = "ORDER_CANCELLATION"
    ORDER_MODIFICATION = "ORDER_MODIFICATION"
    DELIVERY_COMPLAINT = "DELIVERY_COMPLAINT"
    DAMAGED_PRODUCT = "DAMAGED_PRODUCT"
    PAYMENT_ISSUE = "PAYMENT_ISSUE"
    RETURN_REQUEST = "RETURN_REQUEST"
    EXCHANGE_REQUEST = "EXCHANGE_REQUEST"
    REFUND_REQUEST = "REFUND_REQUEST"
    REFUND_STATUS = "REFUND_STATUS"
    ACCOUNT_ISSUE = "ACCOUNT_ISSUE"
    POLICY_QUESTION = "POLICY_QUESTION"
    HUMAN_SUPPORT = "HUMAN_SUPPORT"
    UNKNOWN = "UNKNOWN"


EntityText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
EntityName = Literal[
    "order_id", "customer_identifiers", "product_id", "product_name", "product_variant",
    "tracking_id", "product_category", "budget", "currency", "quantity", "return_reason",
    "cancellation_reason", "requested_delivery_information",
]


class NlpEntities(BaseModel):
    """Represent facts present in the customer message."""

    model_config = ConfigDict(extra="forbid", strict=True)

    order_id: EntityText | None = None
    customer_identifiers: list[EntityText] | None = None
    product_id: EntityText | None = None
    product_name: EntityText | None = None
    product_variant: EntityText | None = None
    tracking_id: EntityText | None = None
    product_category: EntityText | None = None
    budget: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    currency: EntityText | None = None
    quantity: Annotated[int, Field(gt=0)] | None = None
    return_reason: EntityText | None = None
    cancellation_reason: EntityText | None = None
    requested_delivery_information: EntityText | None = None


class NlpPrediction(BaseModel):
    """Validate the provider-owned part of the NLP result."""

    model_config = ConfigDict(extra="forbid")

    language: str = Field(pattern=r"^[a-z]{2,3}$")
    dialect: EntityText | None = None
    intent: ResolveFlowIntent
    sentiment: Literal["positive", "neutral", "negative"]
    urgency: Literal["low", "normal", "high", "critical"] = "normal"
    entities: NlpEntities


class NlpResult(NlpPrediction):
    """Add application-owned clarification fields to a validated prediction."""

    requires_clarification: bool
    missing_entities: list[EntityName]
