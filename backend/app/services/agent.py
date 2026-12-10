"""Execute and audit authorized one-turn agent workflows."""

from collections.abc import Callable
from time import perf_counter

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection

from backend.app.models import platform as t
from backend.app.models import tables as retail
from backend.app.repositories import platform as repo
from backend.app.repositories import retail as rows
from backend.app.schemas.agent import AgentRequest, AgentResult
from backend.app.schemas.conversation_memory import StoredTurnResult
from backend.app.schemas.knowledge import EvidenceHit, RetrievalQuery
from backend.app.schemas.nlp import NlpEntities
from backend.app.services.agent_graph import AgentState, OrderEvidence, build_read_graph
from backend.app.services.auth import Actor
from backend.app.services.conversation_memory import (
    AGENT_STATES,
    lock_conversation,
    previous_order_id,
    remember_turn,
)
from backend.app.services.embeddings import EmbeddingProvider
from backend.app.services.knowledge import retrieve
from backend.app.services.nlp import NlpProvider
from backend.app.services.security import digest


def order_evidence(db: Connection, customer_id: str, entities: NlpEntities) -> OrderEvidence | None:
    """Look up order facts using an explicit order or tracking ID within the customer scope.

    Args:
        db: Connection used to fetch the order and fulfillment records.
        customer_id: Customer verified by the backend for this conversation.
        entities: User-provided identifiers extracted by the classifier.

    Returns:
        The owned order status and tracking references, or None for an unknown
        or ambiguous match.
    """
    order_id = entities.order_id
    if order_id is None and entities.tracking_id is not None:
        candidate = (
            select(retail.order.c.id).join(retail.fulfillment)
            .where(retail.order.c.customer_id == customer_id,
                   retail.fulfillment.c.tracking_ids.contains([entities.tracking_id]))
            .distinct().limit(2)
        )
        matches = db.scalars(candidate).all()
        order_id = matches[0] if len(matches) == 1 else None
    if order_id is None:
        return None
    order = rows.one(db, retail.order, customer_id=customer_id, id=order_id)
    if order is None:
        return None
    tracking_ids = list(dict.fromkeys(
        value for entry in rows.many(db, retail.fulfillment, order_id=order_id)
        for value in entry["tracking_ids"]
    ))
    return {"order_id": order_id, "status": order["status"], "tracking_ids": tracking_ids}


def execute(
    db: Connection, actor: Actor, request: AgentRequest, provider: NlpProvider,
    embedding_provider: Callable[[], EmbeddingProvider],
) -> AgentResult:
    """Run one authorized turn and persist its outcome, summary, and execution audit.

    Args:
        db: Caller-owned transaction for conversation reads and execution logs.
        actor: Active tenant member resolved from a verified access token.
        request: Conversation ID and current customer message.
        provider: NLP classifier invoked by the graph.
        embedding_provider: Lazy factory used only for policy retrieval.

    Returns:
        The execution ID, outcome, response and citation or order evidence.

    Raises:
        HTTPException: If the caller lacks access or the conversation is paused.
        SQLAlchemyError: If a database read or audit write fails.
    """
    conversation = lock_conversation(db, actor, request.conversation_id)
    if conversation["status"] not in AGENT_STATES:
        raise HTTPException(409, "The agent cannot reply in the current conversation state")
    identity = rows.one(db, t.customer_identity, organization_id=actor.organization_id, user_id=actor.user_id)
    customer_id = conversation["customer_id"]
    verified = identity is not None and customer_id is not None and identity["customer_id"] == customer_id
    verified_customer_id = customer_id if verified else None
    configuration = digest([actor.organization_id, "phase5-read-only-v1"])
    db.execute(insert(t.agent_configuration).values(
        id=configuration, organization_id=actor.organization_id, name="Read-only agent v1",
        settings={"workflows": ["order_tracking", "policy"]},
    ).on_conflict_do_nothing(index_elements=["id"]))
    execution = repo.create_resource(db, t.agent_execution, configuration_id=configuration,
                                     organization_id=actor.organization_id, conversation_id=request.conversation_id,
                                     status="running")
    execution_id = execution["id"]

    def lookup_order(owner_id: str, entities: NlpEntities) -> OrderEvidence | None:
        """Load owned order facts and log the match result without identifiers."""
        started = perf_counter()
        result = order_evidence(db, owner_id, entities)
        repo.create_resource(
            db, t.tool_call, organization_id=actor.organization_id, execution_id=execution_id,
            name="read_order_tracking", status="completed", arguments={
                "identifier_type": "order_id" if entities.order_id is not None else "tracking_id",
            }, result={"found": result is not None, "duration_ms": round((perf_counter() - started) * 1000, 1)},
        )
        return result

    def lookup_policy(query: str) -> list[EvidenceHit]:
        """Load policy evidence inside the trusted tenant and log the hit count."""
        started = perf_counter()
        result = retrieve(
            db, RetrievalQuery(query=query[:500], limit=3), "policy",
            organization_id=actor.organization_id, provider=embedding_provider(),
        )
        repo.create_resource(
            db, t.tool_call, organization_id=actor.organization_id, execution_id=execution_id,
            name="retrieve_policy", status="completed", arguments={"scope": "policy"},
            result={"hits": len(result.hits), "duration_ms": round((perf_counter() - started) * 1000, 1)},
        )
        return result.hits

    initial: AgentState = {
        "conversation_id": request.conversation_id, "organization_id": actor.organization_id,
        "customer_id": verified_customer_id, "customer_verified": verified,
        "previous_order_id": previous_order_id(db, actor, request.conversation_id, verified_customer_id),
        "messages": [request.message], "pending_action": None, "approval_required": False,
        "confirmation_required": False,
    }
    started = perf_counter()
    state = build_read_graph(provider, lookup_order, lookup_policy).invoke(initial)
    rows.change(db, t.agent_execution, {"id": execution_id, "organization_id": actor.organization_id},
                status=state["workflow_status"])
    repo.create_resource(
        db, t.audit_log, organization_id=actor.organization_id, actor_id=actor.user_id,
        action="agent.execute", resource=execution_id, details={
            "workflow": state["workflow"], "status": state["workflow_status"],
            "duration_ms": round((perf_counter() - started) * 1000, 1), "error": state.get("error"),
        },
    )
    result = AgentResult(
        execution_id=execution_id, conversation_id=request.conversation_id, workflow=state["workflow"],
        status=state["workflow_status"], intent=state.get("intent"), response=state["final_response"],
        missing_entities=state.get("missing_entities", []), citations=state.get("retrieved_documents", []),
        order_evidence=state.get("tool_results", []), error=state.get("error"),
    )
    remember_turn(
        db, actor, request.message,
        StoredTurnResult(**result.model_dump(), extracted_entities=state.get("entities")),
        verified_customer_id,
    )
    return result
