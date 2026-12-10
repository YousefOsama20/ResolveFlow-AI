"""Route a customer turn through read-only LangGraph workflows."""

import re
from collections.abc import Callable
from typing import Literal

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from typing_extensions import TypedDict

from backend.app.schemas.knowledge import EvidenceHit
from backend.app.schemas.nlp import EntityName, NlpEntities, ResolveFlowIntent
from backend.app.services.nlp import NlpProvider, analyze_message, normalize_message
from backend.app.services.openrouter_nlp import NlpProviderError

Workflow = Literal["order_tracking", "policy", "unsupported", "classification_error"]
Status = Literal["completed", "needs_input", "denied", "not_found", "unsupported", "failed"]


class OrderEvidence(TypedDict):
    """Contain the minimum order facts needed to answer a tracking question."""

    order_id: str
    status: str
    tracking_ids: list[str]


class AgentState(TypedDict, total=False):
    """Carry trusted identity, extracted fields, evidence, and the turn result."""

    conversation_id: str
    organization_id: str
    customer_id: str | None
    customer_verified: bool
    previous_order_id: str | None
    messages: list[str]
    language: str
    dialect: str | None
    intent: ResolveFlowIntent
    entities: NlpEntities
    sentiment: str
    urgency: str
    retrieved_documents: list[EvidenceHit]
    tool_results: list[OrderEvidence]
    pending_action: None
    confirmation_required: bool
    approval_required: bool
    workflow: Workflow
    workflow_status: Status
    missing_entities: list[EntityName]
    error: str | None
    final_response: str


OrderLookup = Callable[[str, NlpEntities], OrderEvidence | None]
PolicyLookup = Callable[[str], list[EvidenceHit]]
TRACKING_FOLLOW_UPS = frozenset({
    "where is it", "where is it now", "has it arrived", "is it delivered yet", "when will it arrive",
    "and when will it arrive", "هو فين دلوقتي", "هيوصل امتى",
})


def is_tracking_follow_up(state: AgentState) -> bool:
    """Recognize explicit tracking follow-ups when a verified prior order is available."""
    message = normalize_message(state["messages"][-1]).casefold().rstrip("?.!؟ ")
    return state.get("previous_order_id") is not None and message in TRACKING_FOLLOW_UPS


def build_read_graph(
    provider: NlpProvider, lookup_order: OrderLookup, lookup_policy: PolicyLookup,
) -> CompiledStateGraph:
    """Build the first Phase 5 graph with tracking and policy workflows.

    Args:
        provider: NLP classifier used to extract intent and entities.
        lookup_order: Ownership-scoped order and fulfillment lookup.
        lookup_policy: Policy retrieval already bound to the verified tenant.

    Returns:
        A compiled graph that handles one customer turn without business writes.
    """
    def classify(state: AgentState) -> AgentState:
        """Extract NLP fields while keeping the caller's trusted identity intact."""
        try:
            result = analyze_message(state["messages"][-1], provider)
        except (NlpProviderError, ValueError):
            return {"workflow": "classification_error", "workflow_status": "failed",
                    "error": "nlp_prediction_failed", "final_response": "I couldn’t classify your request right now."}
        return {
            "language": result.language, "dialect": result.dialect, "intent": result.intent,
            "entities": result.entities, "sentiment": result.sentiment, "urgency": result.urgency,
            "missing_entities": result.missing_entities,
        }

    def route(state: AgentState) -> Literal["tracking", "policy", "unsupported", "__end__"]:
        """Choose an allowlisted node from the validated customer intent."""
        if state.get("workflow_status") == "failed":
            return END
        if state["intent"] in {ResolveFlowIntent.ORDER_TRACKING, ResolveFlowIntent.DELIVERY_COMPLAINT}:
            return "tracking"
        if state["intent"] in {ResolveFlowIntent.GENERAL_QUESTION, ResolveFlowIntent.UNKNOWN} and is_tracking_follow_up(state):
            return "tracking"
        if state["intent"] == ResolveFlowIntent.POLICY_QUESTION:
            return "policy"
        return "unsupported"

    def tracking(state: AgentState) -> AgentState:
        """Check verification and identifiers before returning owned order facts."""
        customer_id = state.get("customer_id")
        if not state.get("customer_verified") or customer_id is None:
            return {"workflow": "order_tracking", "workflow_status": "denied",
                    "final_response": "Verify your customer identity before requesting order details."}
        entities = state["entities"].model_copy()
        message = normalize_message(state["messages"][-1])
        for field in ("order_id", "tracking_id"):
            value = getattr(entities, field)
            if value is not None and not re.search(rf"(?<!\w){re.escape(value)}(?!\w)", message):
                setattr(entities, field, None)
        if entities.order_id is None and entities.tracking_id is None and is_tracking_follow_up(state):
            entities.order_id = state["previous_order_id"]
        if entities.order_id is None and entities.tracking_id is None:
            return {"workflow": "order_tracking", "workflow_status": "needs_input",
                    "missing_entities": ["order_id"],
                    "final_response": "Please share your order ID or tracking reference."}
        evidence = lookup_order(customer_id, entities)
        if evidence is None:
            return {"workflow": "order_tracking", "workflow_status": "not_found",
                    "final_response": "I couldn’t identify an order in your account. Please check the order ID."}
        status = f"Order {evidence['order_id']} is {evidence['status']}."
        references = ", ".join(evidence["tracking_ids"])
        response = f"{status} Tracking references: {references}." if references else status
        return {"workflow": "order_tracking", "workflow_status": "completed",
                "tool_results": [evidence], "final_response": response, "missing_entities": []}

    def policy(state: AgentState) -> AgentState:
        """Return a cited policy excerpt or an explicit insufficient-evidence response."""
        try:
            evidence = lookup_policy(state["messages"][-1])
        except (OSError, RuntimeError, ValueError):
            return {"workflow": "policy", "workflow_status": "failed",
                    "error": "retrieval_unavailable", "final_response": "I couldn’t retrieve policy evidence right now."}
        if not evidence:
            return {"workflow": "policy", "workflow_status": "not_found",
                    "final_response": "I couldn’t find enough policy evidence to answer that question."}
        first = evidence[0]
        excerpt = first.body.strip()[:1400]
        return {"workflow": "policy", "workflow_status": "completed",
                "retrieved_documents": evidence,
                "final_response": f"{first.section}\n\n{excerpt}\n\nSource: {first.source_url}"}

    def unsupported(state: AgentState) -> AgentState:
        """End safely when the classified workflow has no enabled tools."""
        return {"workflow": "unsupported", "workflow_status": "unsupported",
                "final_response": "This workflow is not enabled in the agent yet."}

    graph = StateGraph(AgentState)
    graph.add_node("classify", classify)
    graph.add_node("tracking", tracking)
    graph.add_node("policy", policy)
    graph.add_node("unsupported", unsupported)
    graph.add_edge(START, "classify")
    graph.add_conditional_edges("classify", route)
    for node in ("tracking", "policy", "unsupported"):
        graph.add_edge(node, END)
    return graph.compile()
