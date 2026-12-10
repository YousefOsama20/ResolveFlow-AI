"""Coordinate tenant-scoped agent memory and human conversation ownership."""

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection, RowMapping

from backend.app.models import platform as t
from backend.app.repositories import platform as repo
from backend.app.repositories import retail as rows
from backend.app.schemas.conversation_memory import (
    ConversationSummary,
    HandoffContext,
    StoredTurnResult,
)
from backend.app.schemas.platform import Conversation
from backend.app.services.auth import ADMINS, WRITERS, Actor, permit
from backend.app.services.platform import audit, scoped
from backend.app.services.security import digest

AGENT_STATES = frozenset({"ACTIVE", "WAITING_FOR_CUSTOMER"})
TURN_LIMIT = 20


def lock_conversation(db: Connection, actor: Actor, conversation_id: str) -> RowMapping:
    """Lock a tenant conversation until the current request transaction ends.

    Args:
        db: Active request transaction.
        actor: Authenticated member of the organization.
        conversation_id: Requested conversation identifier.

    Returns:
        The conversation row, including its current status and assignment.

    Raises:
        HTTPException: If the member cannot write (403) or the conversation is outside their tenant (404).
    """
    permit(actor, WRITERS)
    row = rows.one(db, t.conversation, lock=True, id=conversation_id, organization_id=actor.organization_id)
    if row is None:
        raise HTTPException(404, "Resource not found")
    return row


def recent_turns(db: Connection, actor: Actor, conversation_id: str, limit: int = TURN_LIMIT) -> list[RowMapping]:
    """Read newest agent turns first for a conversation already authorized by the caller."""
    table = t.agent_turn
    query = select(table).filter_by(organization_id=actor.organization_id, conversation_id=conversation_id)
    return list(db.execute(query.order_by(table.c.created_at.desc(), table.c.id.desc()).limit(limit)).mappings())


def previous_order_id(db: Connection, actor: Actor, conversation_id: str, customer_id: str | None) -> str | None:
    """Return the most recent verified order reference for the same verified customer, if available."""
    if customer_id is None:
        return None
    recent = recent_turns(db, actor, conversation_id, limit=1)
    if not recent or recent[0]["verified_customer_id"] != customer_id:
        return None
    result = StoredTurnResult.model_validate(recent[0]["result"])
    return result.order_evidence[0]["order_id"] if result.status == "completed" and result.order_evidence else None


def summary_id(actor: Actor, conversation_id: str) -> str:
    """Derive the stable ID of this conversation's generated summary."""
    return digest([actor.organization_id, conversation_id, "agent-summary-v1"])


def summarize_turn(message: str, result: StoredTurnResult, earlier_turns: list[RowMapping]) -> str:
    """Summarize the latest issue and next step with a short history of customer statements.

    Args:
        message: What the customer wrote, which may contain unverified claims.
        result: Validated agent outcome, including facts and sources from executed tools.
        earlier_turns: Recent turns before the current one, ordered newest first.

    Returns:
        A short, labeled summary derived without another model request.
    """
    problem = " ".join(message.split())[:500]
    verified = [f"Order {order['order_id']} status: {order['status']}." for order in result.order_evidence]
    verified.extend(f"Policy section retrieved: {hit.section} ({hit.source_url})." for hit in result.citations[:1])
    actions = {
        "completed": "The agent answered with the available evidence.",
        "needs_input": "Wait for the customer to supply the missing information.",
        "denied": "Verify the customer identity before sharing order details.",
        "not_found": "Verify the reference or review the question with an employee.",
        "unsupported": "An employee can review the unsupported request.",
        "failed": "Retry the request or ask an employee to review it.",
    }
    earlier = [
        f"Earlier customer statement: {' '.join(turn['customer_message'].split())[:160]}"
        for turn in reversed(earlier_turns)
    ]
    return "\n".join((
        *earlier,
        f"Customer statement: {problem}",
        f"Verified evidence: {' '.join(verified) or 'No verified facts recorded.'}",
        f"Agent outcome: {result.status}.",
        f"Next step: {actions[result.status]}",
    ))


def remember_turn(
    db: Connection, actor: Actor, message: str, result: StoredTurnResult, verified_customer_id: str | None,
) -> None:
    """Save a turn and replace its short summary in the caller's locked transaction.

    Args:
        db: Transaction holding the conversation lock.
        actor: Authenticated tenant member running the turn.
        message: Current customer input.
        result: Validated outcome including citations, verified tool results, and extracted entities.
        verified_customer_id: Customer verified for this turn, or None when unavailable.

    Note:
        Save only the latest twenty agent turns. Keep staff messages and the execution audit independently.
    """
    table = t.agent_turn
    scope = {"organization_id": actor.organization_id, "conversation_id": result.conversation_id}
    earlier_turns = recent_turns(db, actor, result.conversation_id, limit=2)
    repo.create_resource(
        db, table, **scope, execution_id=result.execution_id, verified_customer_id=verified_customer_id,
        customer_message=message, result=result.model_dump(mode="json"), created_at=func.clock_timestamp(),
    )
    expired = (
        select(table.c.id).filter_by(**scope)
        .order_by(table.c.created_at.desc(), table.c.id.desc()).offset(TURN_LIMIT)
    )
    db.execute(delete(table).filter_by(**scope).where(table.c.id.in_(expired)))
    body = summarize_turn(message, result, earlier_turns)
    db.execute(insert(t.conversation_summary).values(
        **scope, id=summary_id(actor, result.conversation_id), body=body,
    ).on_conflict_do_update(index_elements=["id"], set_={"body": body}))
    if result.status != "failed":
        rows.change(
            db, t.conversation, {"organization_id": actor.organization_id, "id": result.conversation_id},
            status="WAITING_FOR_CUSTOMER" if result.status == "needs_input" else "ACTIVE",
        )


def get_summary(db: Connection, actor: Actor, conversation_id: str) -> ConversationSummary:
    """Return the generated summary to a write-capable member of the conversation's tenant."""
    permit(actor, WRITERS)
    scoped(db, actor, t.conversation, conversation_id)
    row = rows.one(db, t.conversation_summary, id=summary_id(actor, conversation_id),
                   organization_id=actor.organization_id, conversation_id=conversation_id)
    return ConversationSummary(conversation_id=conversation_id, body=row["body"] if row is not None else None)


def handoff(db: Connection, actor: Actor, conversation_id: str, reason: str) -> HandoffContext:
    """Assign a conversation to the requesting employee and return the support context.

    Args:
        db: Request transaction used to lock, assign, and audit the conversation.
        actor: Employee taking over the conversation.
        conversation_id: Target conversation in the employee's tenant.
        reason: Validated explanation supplied by the employee.

    Returns:
        The assignment, generated summary, latest platform messages, and retained agent turns.

    Raises:
        HTTPException: If the conversation is inaccessible or its current state forbids takeover.
    """
    row = lock_conversation(db, actor, conversation_id)
    if row["status"] == "HUMAN_ASSIGNED" and row["assigned_to"] == actor.user_id:
        conversation = Conversation.model_validate(row)
    else:
        if row["status"] not in AGENT_STATES:
            raise HTTPException(409, "Conversation cannot be handed off in its current state")
        values = {"status": "HUMAN_ASSIGNED", "assigned_to": actor.user_id, "handoff_reason": reason}
        rows.change(db, t.conversation, {"id": conversation_id, "organization_id": actor.organization_id}, **values)
        audit(db, actor, "conversation.handoff", conversation_id)
        conversation = Conversation.model_validate({**row, **values})
    recent_messages = select(t.message).filter_by(
        organization_id=actor.organization_id, conversation_id=conversation_id,
    ).order_by(t.message.c.created_at.desc(), t.message.c.id.desc()).limit(TURN_LIMIT)
    return HandoffContext(
        conversation=conversation, summary=get_summary(db, actor, conversation_id),
        recent_messages=list(db.execute(recent_messages).mappings()),
        recent_agent_turns=recent_turns(db, actor, conversation_id),
    )


def resume(db: Connection, actor: Actor, conversation_id: str) -> Conversation:
    """Return control to the agent as the assigned employee or a tenant admin.

    Args:
        db: Transaction used to lock the conversation and persist the transition.
        actor: Employee requesting the release of human control.
        conversation_id: Target conversation in the employee's tenant.

    Returns:
        The active conversation with the assignment cleared.

    Raises:
        HTTPException: If the conversation is inaccessible, unassigned, or assigned to another employee.
    """
    row = lock_conversation(db, actor, conversation_id)
    if row["status"] != "HUMAN_ASSIGNED":
        raise HTTPException(409, "Conversation is not under human control")
    if row["assigned_to"] != actor.user_id and actor.role not in ADMINS:
        raise HTTPException(403, "Only the assigned employee or an admin can resume the agent")
    values = {"status": "ACTIVE", "assigned_to": None, "handoff_reason": None}
    rows.change(db, t.conversation, {"id": conversation_id, "organization_id": actor.organization_id}, **values)
    audit(db, actor, "conversation.resume", conversation_id)
    return Conversation.model_validate({**row, **values})


def delete_memory(db: Connection, actor: Actor, conversation_id: str) -> None:
    """Erase stored agent turns and the generated summary as a tenant admin, and audit the deletion."""
    permit(actor, ADMINS)
    lock_conversation(db, actor, conversation_id)
    scope = {"organization_id": actor.organization_id, "conversation_id": conversation_id}
    db.execute(delete(t.agent_turn).filter_by(**scope))
    db.execute(delete(t.conversation_summary).filter_by(id=summary_id(actor, conversation_id), **scope))
    audit(db, actor, "conversation.memory.delete", conversation_id)
