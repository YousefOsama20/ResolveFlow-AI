"""Map published Bitext labels onto the ResolveFlow workflow taxonomy."""

from backend.app.schemas.nlp import ResolveFlowIntent as Intent

_LABELS_BY_INTENT = {
    Intent.GENERAL_QUESTION: (
        "sales_period", "shipping_costs", "store_location", "store_opening_hours", "use_app",
    ),
    Intent.PRODUCT_INQUIRY: ("product_information",),
    Intent.PRODUCT_AVAILABILITY: ("availability", "availability_in_store", "availability_online"),
    Intent.ORDER_TRACKING: ("track_order", "track_delivery"),
    Intent.ORDER_CANCELLATION: ("cancel_order",),
    Intent.ORDER_MODIFICATION: ("change_order",),
    Intent.DELIVERY_COMPLAINT: ("delivery_issue", "missing_item", "wrong_item"),
    Intent.DAMAGED_PRODUCT: ("damaged_delivery",),
    Intent.PAYMENT_ISSUE: ("payment_issue",),
    Intent.RETURN_REQUEST: ("return_product", "return_product_in_store", "return_product_online"),
    Intent.EXCHANGE_REQUEST: ("exchange_product", "exchange_product_in_store"),
    Intent.REFUND_REQUEST: ("request_refund",),
    Intent.REFUND_STATUS: ("refund_status",),
    Intent.ACCOUNT_ISSUE: (
        "change_account", "close_account", "open_account", "recover_password", "request_right_to_rectification",
    ),
    Intent.POLICY_QUESTION: ("refund_policy", "return_policy", "payment_methods"),
    Intent.HUMAN_SUPPORT: ("customer_service", "human_agent"),
    # These source labels have no direct match or need message-level context.
    Intent.UNKNOWN: (
        "add_product", "delivery_time", "order_history", "pay", "product_issue", "remove_product",
        "request_invoice", "submit_feedback", "submit_product_feedback", "submit_product_idea", "technical_issue",
    ),
}

BITEXT_TO_RESOLVEFLOW = {
    label: intent for intent, labels in _LABELS_BY_INTENT.items() for label in labels
}


def map_bitext_intent(source_label: str) -> Intent:
    """Return the application intent for an original Bitext label."""
    return BITEXT_TO_RESOLVEFLOW.get(source_label, Intent.UNKNOWN)
