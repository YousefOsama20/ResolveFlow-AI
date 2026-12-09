"""Classify normalized customer messages through an injectable NLP provider."""

import unicodedata
from collections.abc import Mapping
from typing import Protocol

from backend.app.schemas.nlp import EntityName, NlpPrediction, NlpResult, ResolveFlowIntent

MAX_MESSAGE_CHARS = 8000


class NlpProvider(Protocol):
    """Return provider-owned fields from one normalized message."""

    def analyze(self, text: str) -> Mapping[str, object]:
        """Extract language, intent, sentiment, urgency, and entities."""
        ...


_ORDER_REQUIRED = {
    ResolveFlowIntent.ORDER_CANCELLATION,
    ResolveFlowIntent.ORDER_MODIFICATION,
    ResolveFlowIntent.RETURN_REQUEST,
    ResolveFlowIntent.EXCHANGE_REQUEST,
    ResolveFlowIntent.REFUND_REQUEST,
    ResolveFlowIntent.REFUND_STATUS,
}


def normalize_message(text: str) -> str:
    """Normalize Unicode and whitespace while preserving identifiers and punctuation."""
    return " ".join(unicodedata.normalize("NFC", text).split())


def analyze_message(text: str, provider: NlpProvider) -> NlpResult:
    """Classify a customer message and determine whether clarification is needed.

    Normalize whitespace and Unicode before calling the provider once.
    Tracking and delivery complaints accept either an order ID or a tracking
    ID. Cancellation requires an order ID and a reason.

    Args:
        text: Customer message with at most MAX_MESSAGE_CHARS characters.
        provider: Analyzer that accepts normalized text and may call an
            external service.

    Returns:
        Validated language, intent, sentiment, urgency, entities, and the
        names of any required entities missing for the selected workflow.

    Raises:
        ValueError: If the input is blank or exceeds the character limit.
        ValidationError: If the provider returns fields that violate the
            prediction schema.
        NlpProviderError: If the OpenAI adapter cannot return a usable
            prediction.
    """
    if len(text) > MAX_MESSAGE_CHARS:
        raise ValueError("Customer message exceeds the character limit")
    normalized = normalize_message(text)
    if not normalized:
        raise ValueError("Customer message is empty")

    prediction = NlpPrediction.model_validate(provider.analyze(normalized))
    missing: list[EntityName] = []
    entities = prediction.entities
    if prediction.intent in _ORDER_REQUIRED and entities.order_id is None:
        missing.append("order_id")
    if prediction.intent in {ResolveFlowIntent.DELIVERY_COMPLAINT, ResolveFlowIntent.ORDER_TRACKING}:
        if entities.order_id is None and entities.tracking_id is None:
            missing.append("order_id")
    if prediction.intent == ResolveFlowIntent.ORDER_CANCELLATION and entities.cancellation_reason is None:
        missing.append("cancellation_reason")

    return NlpResult(
        **prediction.model_dump(),
        requires_clarification=bool(missing),
        missing_entities=missing,
    )
