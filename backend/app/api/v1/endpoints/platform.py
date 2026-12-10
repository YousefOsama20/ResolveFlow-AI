"""Expose account, organization, conversation and ticket workflows."""

from collections.abc import Sequence
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy.engine import RowMapping

from backend.app.api.v1.endpoints.retail import DB, Limit, Offset
from backend.app.models import platform as t
from backend.app.models import tables as retail
from backend.app.repositories import platform as repo
from backend.app.schemas import platform as schema
from backend.app.schemas.conversation_memory import (
    ConversationSummary,
    HandoffContext,
    HandoffInput,
    RecentAgentTurn,
)
from backend.app.schemas.retail import Customer
from backend.app.services import auth, conversation_memory
from backend.app.services import platform as service

router = APIRouter()


def claims(db: DB, authorization: Annotated[str | None, Header()] = None) -> dict[str, Any]:
    """Authenticate the platform bearer header.

    Args:
        db: Connection in the request transaction.
        authorization: Header carrying an access JWT.

    Returns:
        Validated claims for the live session.

    Raises:
        HTTPException: If authentication fails (401) or signing is unavailable (503).
    """
    return auth.authenticate(db, authorization)


Claims = Annotated[dict, Depends(claims, scope="function")]


def actor(
    db: DB, token: Claims, organization_id: Annotated[str, Header(alias="X-Organization-ID", max_length=128)],
) -> auth.Actor:
    """Resolve the current role for the selected organization.

    Args:
        db: Connection in the request transaction.
        token: Validated access claims for the active session.
        organization_id: Organization ID from X-Organization-ID.

    Returns:
        The caller's current organization membership.

    Raises:
        HTTPException: If the caller lacks membership in that organization (404).
    """
    return auth.membership(db, token, organization_id)


Actor = Annotated[auth.Actor, Depends(actor, scope="function")]


@router.post("/auth/register", response_model=schema.Account, status_code=201)
def register(payload: schema.Registration, db: DB) -> dict[str, str]:
    """Register a platform account.

    Args:
        payload: Email and password meeting the registration requirements.
        db: Connection in the request transaction.

    Returns:
        The public account ID and email.

    Raises:
        HTTPException: If the email is already registered (409).
    """
    return auth.register(db, payload.email, payload.password)


@router.post("/auth/login", response_model=schema.Tokens)
def login(payload: schema.Credentials, db: DB) -> dict[str, str]:
    """Start a platform session.

    Args:
        payload: Account email and password.
        db: Connection in the request transaction.

    Returns:
        The session's access and refresh tokens.

    Raises:
        HTTPException: If credentials are invalid (401) or signing is unavailable (503).
    """
    return auth.login(db, payload.email, payload.password)


@router.post("/auth/refresh", response_model=schema.Tokens)
def refresh(payload: schema.Refresh, db: DB) -> dict[str, str]:
    """Rotate the current refresh token.

    Args:
        payload: The current refresh JWT.
        db: Connection in the request transaction.

    Returns:
        Replacement tokens with the original session deadline.

    Raises:
        HTTPException: If the token or session is invalid (401) or signing is unavailable (503).
    """
    return auth.rotate(db, payload.refresh_token)


@router.post("/auth/logout", status_code=204)
def logout(db: DB, token: Claims) -> Response:
    """Revoke the caller's current session.

    Args:
        db: Connection in the request transaction.
        token: Validated access claims for the active session.

    Returns:
        An empty HTTP 204 response.
    """
    auth.logout(db, token)
    return Response(status_code=204)


@router.get("/organizations", response_model=list[schema.Organization])
def organizations(db: DB, token: Claims) -> list[RowMapping]:
    """List the caller's organization memberships.

    Args:
        db: Connection in the request transaction.
        token: Validated access claims for the active session.

    Returns:
        Organizations and current roles, ordered by creation time and ID.
    """
    return service.organizations(db, token["sub"])


@router.post("/organizations", response_model=schema.Organization, status_code=201)
def create_organization(payload: schema.OrganizationInput, db: DB, token: Claims) -> dict[str, Any]:
    """Create an organization and assign the caller as owner.

    Args:
        payload: Validated organization name.
        db: Connection in the request transaction.
        token: Validated access claims for the active session.

    Returns:
        The organization with the caller's owner role.
    """
    return service.create_organization(db, token["sub"], payload.name)


@router.post("/organization/members", response_model=schema.Membership, status_code=201)
def add_member(payload: schema.MembershipInput, db: DB, current: Actor) -> RowMapping:
    """Add an existing account to the acting organization.

    Args:
        payload: Account ID and requested role.
        db: Connection in the request transaction.
        current: Authenticated membership for the selected organization.

    Returns:
        The new membership.

    Raises:
        HTTPException: If the actor lacks permission (403), the account is missing (404),
            or it is already a member (409).
    """
    return service.add_member(db, current, payload.user_id, payload.role)


@router.get("/customers", response_model=list[Customer])
def customers(db: DB, current: Actor, offset: Offset = 0, limit: Limit = 25) -> Sequence[RowMapping]:
    """List customer profiles in the acting organization.

    Args:
        db: Connection in the request transaction.
        current: Authenticated membership for the selected organization.
        offset: Number of matching rows to skip.
        limit: Page size from 1 to 100.

    Returns:
        A page ordered by customer ID.
    """
    from backend.app.repositories import retail as rows

    return rows.many(db, retail.customer, offset, limit, organization_id=current.organization_id)


@router.post("/customers", response_model=Customer, status_code=201)
def create_customer(payload: schema.CustomerInput, db: DB, current: Actor) -> RowMapping:
    """Create a customer in the acting organization.

    Args:
        payload: Email, full name, and default postal address.
        db: Connection in the request transaction.
        current: Authenticated membership for the selected organization.

    Returns:
        The inserted customer profile.

    Raises:
        HTTPException: If the actor lacks write permission (403).
    """
    return service.create_customer(db, current, payload.model_dump(mode="json"))


@router.post("/customers/{customer_id}/identity", response_model=schema.Identity, status_code=201)
def verify_customer(customer_id: str, payload: schema.IdentityInput, db: DB, current: Actor) -> RowMapping:
    """Record an administrator's verified customer link.

    Args:
        customer_id: Customer in the acting organization.
        payload: Account ID and affirmative identity attestation.
        db: Connection in the request transaction.
        current: Authenticated membership for the selected organization.

    Returns:
        The verified link and attesting member.

    Raises:
        HTTPException: If permission is missing (403), either record is unavailable (404),
            or a verified link conflicts (409).
    """
    return service.link_identity(db, current, customer_id, payload.user_id)


@router.post("/conversations", response_model=schema.Conversation, status_code=201)
def create_conversation(payload: schema.ConversationInput, db: DB, current: Actor) -> RowMapping:
    """Create a conversation in the acting organization.

    Args:
        payload: Subject and optional same-organization customer ID.
        db: Connection in the request transaction.
        current: Authenticated membership for the selected organization.

    Returns:
        The new conversation.

    Raises:
        HTTPException: If permission is missing (403) or the customer is unavailable (404).
    """
    return service.create_conversation(db, current, payload.subject, payload.customer_id)


@router.get("/conversations", response_model=list[schema.Conversation])
def conversations(db: DB, current: Actor, offset: Offset = 0, limit: Limit = 25) -> list[RowMapping]:
    """List conversations in the acting organization.

    Args:
        db: Connection in the request transaction.
        current: Authenticated membership for the selected organization.
        offset: Number of matching rows to skip.
        limit: Page size from 1 to 100.

    Returns:
        A page ordered by creation time and ID.
    """
    return repo.page(db, t.conversation, current.organization_id, offset, limit)


@router.get("/conversations/{conversation_id}", response_model=schema.Conversation)
def conversation(conversation_id: str, db: DB, current: Actor) -> RowMapping:
    """Read a conversation in the acting organization.

    Args:
        conversation_id: Requested conversation ID.
        db: Connection in the request transaction.
        current: Authenticated membership for the selected organization.

    Returns:
        The matching conversation.

    Raises:
        HTTPException: If the conversation is unavailable in this organization (404).
    """
    return service.scoped(db, current, t.conversation, conversation_id)


@router.post("/conversations/{conversation_id}/handoff", response_model=HandoffContext)
def handoff_conversation(conversation_id: str, payload: HandoffInput, db: DB, current: Actor) -> HandoffContext:
    """Pause autonomous replies and return the transcript and evidence to the employee."""
    return conversation_memory.handoff(db, current, conversation_id, payload.reason)


@router.post("/conversations/{conversation_id}/resume", response_model=schema.Conversation)
def resume_conversation(conversation_id: str, db: DB, current: Actor) -> schema.Conversation:
    """Allow an assignee or admin to explicitly return control to the agent."""
    return conversation_memory.resume(db, current, conversation_id)


@router.get("/conversations/{conversation_id}/summary", response_model=ConversationSummary)
def conversation_summary(conversation_id: str, db: DB, current: Actor) -> ConversationSummary:
    """Read the generated conversation summary within the active organization."""
    return conversation_memory.get_summary(db, current, conversation_id)


@router.get("/conversations/{conversation_id}/agent-turns", response_model=list[RecentAgentTurn])
def conversation_agent_turns(conversation_id: str, db: DB, current: Actor) -> list[RecentAgentTurn]:
    """Return recent customer and agent turns to write-capable members of the conversation tenant."""
    auth.permit(current, auth.WRITERS)
    service.scoped(db, current, t.conversation, conversation_id)
    return [RecentAgentTurn.model_validate(row) for row in conversation_memory.recent_turns(db, current, conversation_id)]


@router.delete("/conversations/{conversation_id}/agent-memory", status_code=204)
def delete_agent_memory(conversation_id: str, db: DB, current: Actor) -> Response:
    """Let a tenant admin remove the conversation's agent turns and generated summary."""
    conversation_memory.delete_memory(db, current, conversation_id)
    return Response(status_code=204)


@router.post("/conversations/{conversation_id}/messages", response_model=schema.Message, status_code=201)
def post_message(conversation_id: str, payload: schema.MessageInput, db: DB, current: Actor) -> RowMapping:
    """Append a message to a conversation.

    Args:
        conversation_id: Parent conversation ID.
        payload: Validated message body.
        db: Connection in the request transaction.
        current: Authenticated membership for the selected organization.

    Returns:
        The stored message and author ID.

    Raises:
        HTTPException: If permission is missing (403) or the conversation is unavailable (404).
    """
    return service.create_message(db, current, conversation_id, payload.body)


@router.get("/conversations/{conversation_id}/messages", response_model=list[schema.Message])
def messages(conversation_id: str, db: DB, current: Actor, offset: Offset = 0, limit: Limit = 25) -> list[RowMapping]:
    """List messages for a conversation.

    Args:
        conversation_id: Parent conversation ID.
        db: Connection in the request transaction.
        current: Authenticated membership for the selected organization.
        offset: Number of matching rows to skip.
        limit: Page size from 1 to 100.

    Returns:
        A page ordered by creation time and ID.

    Raises:
        HTTPException: If the conversation is unavailable in this organization (404).
    """
    service.scoped(db, current, t.conversation, conversation_id)
    return repo.page(db, t.message, current.organization_id, offset, limit, conversation_id=conversation_id)


@router.get("/tickets", response_model=list[schema.Ticket])
def tickets(db: DB, current: Actor, offset: Offset = 0, limit: Limit = 25) -> list[RowMapping]:
    """List support tickets in the acting organization.

    Args:
        db: Connection in the request transaction.
        current: Authenticated membership for the selected organization.
        offset: Number of matching rows to skip.
        limit: Page size from 1 to 100.

    Returns:
        A page ordered by creation time and ID.
    """
    return repo.page(db, t.ticket, current.organization_id, offset, limit)


@router.post("/tickets", response_model=schema.Ticket, status_code=201)
def create_ticket(payload: schema.TicketInput, db: DB, current: Actor) -> RowMapping:
    """Open a ticket in the acting organization.

    Args:
        payload: Subject, description, and optional customer and conversation IDs.
        db: Connection in the request transaction.
        current: Authenticated membership for the selected organization.

    Returns:
        The new ticket with open status.

    Raises:
        HTTPException: If permission is missing (403), a reference is unavailable (404),
            or the supplied customer conflicts with the conversation (422).
    """
    return service.create_ticket(db, current, payload.model_dump())


@router.patch("/tickets/{ticket_id}", response_model=schema.Ticket)
def update_ticket(ticket_id: str, payload: schema.TicketUpdate, db: DB, current: Actor) -> RowMapping:
    """Set a support ticket's status.

    Args:
        ticket_id: Ticket in the acting organization.
        payload: Requested ticket status.
        db: Connection in the request transaction.
        current: Authenticated membership for the selected organization.

    Returns:
        The updated ticket.

    Raises:
        HTTPException: If permission is missing (403) or the ticket is unavailable (404).
    """
    return service.update_ticket(db, current, ticket_id, payload.model_dump())
