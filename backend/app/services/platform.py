"""Business operations for organizations, conversations and support tickets."""

from typing import Any

from fastapi import HTTPException
from sqlalchemy import Table, select
from sqlalchemy.engine import Connection, RowMapping
from sqlalchemy.exc import IntegrityError

from backend.app.models import platform as t
from backend.app.models import tables as retail
from backend.app.repositories import platform as repo
from backend.app.repositories import retail as rows
from backend.app.services.auth import ADMINS, WRITERS, Actor, permit


def scoped(db: Connection, actor: Actor, table: Table, resource_id: str) -> RowMapping:
    """Load a resource belonging to the acting organization.

    Args:
        db: Connection in the caller's transaction.
        actor: Acting user's current organization membership.
        table: Table with id and organization_id columns.
        resource_id: Requested resource ID.

    Returns:
        The matching row.

    Raises:
        HTTPException: If the resource is absent or outside the organization (404).
    """
    row = rows.one(db, table, id=resource_id, organization_id=actor.organization_id)
    if row is None:
        raise HTTPException(404, "Resource not found")
    return row


def audit(db: Connection, actor: Actor, action: str, resource: str, **details: Any) -> RowMapping:
    """Insert an audit entry in the transaction for the business action.

    Args:
        db: Connection in the caller's transaction.
        actor: Acting user's current organization membership.
        action: Event name, such as ticket.update.
        resource: ID of the affected resource.
        **details: Event-specific JSON-compatible data.

    Returns:
        The inserted audit row.
    """
    return repo.create_resource(db, t.audit_log, organization_id=actor.organization_id, actor_id=actor.user_id,
                                action=action, resource=resource, details=details)


def organizations(db: Connection, user_id: str) -> list[RowMapping]:
    """List organizations where the account has a membership.

    Args:
        db: Connection in the caller's transaction.
        user_id: Authenticated platform account ID.

    Returns:
        Organization rows with the user's role, ordered by creation time and ID.
    """
    return list(db.execute(
        select(t.organization, t.member.c.role).join(t.member).where(t.member.c.user_id == user_id)
        .order_by(t.organization.c.created_at, t.organization.c.id)
    ).mappings())


def create_organization(db: Connection, user_id: str, name: str) -> dict[str, Any]:
    """Create an organization and assign its first owner.

    Insert the organization and owner membership in the same transaction.

    Args:
        db: Connection in the caller's transaction.
        user_id: Existing account ID to receive the owner role.
        name: Validated organization name.

    Returns:
        Organization fields with the new owner's role.
    """
    row = repo.create_resource(db, t.organization, name=name)
    repo.create(db, t.member, organization_id=row["id"], user_id=user_id, role="owner")
    return {**row, "role": "owner"}


def add_member(db: Connection, actor: Actor, user_id: str, role: str) -> RowMapping:
    """Add an existing account to the acting organization.

    Owners and admins can add members. Granting admin requires an owner.
    Write an audit entry after inserting the membership.

    Args:
        db: Connection in the caller's transaction.
        actor: Acting user's current organization membership.
        user_id: Existing platform account ID.
        role: Role to grant. The public endpoint accepts admin, agent, or viewer.

    Returns:
        The inserted membership row.

    Raises:
        HTTPException: If the actor lacks permission (403), the account is missing
            (404), or the account is already a member (409).
    """
    permit(actor, ADMINS)
    if role == "admin":
        permit(actor, {"owner"})
    if rows.one(db, t.user, id=user_id) is None:
        raise HTTPException(404, "Account not found")
    try:
        with db.begin_nested():
            row = repo.create(db, t.member, organization_id=actor.organization_id, user_id=user_id, role=role)
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise HTTPException(409, "Account already belongs to the organization") from None
        raise
    audit(db, actor, "member.add", user_id, role=role)
    return row


def create_customer(db: Connection, actor: Actor, values: dict[str, Any]) -> RowMapping:
    """Create an organization customer and store its default address.

    Insert the customer profile and separate address record, then audit creation.

    Args:
        db: Connection in the caller's transaction.
        actor: Acting user's current organization membership.
        values: Validated email, name, and address from the customer request.

    Returns:
        The inserted customer row.

    Raises:
        HTTPException: If the actor lacks write permission (403).
    """
    permit(actor, WRITERS)
    row = repo.create_resource(db, retail.customer, organization_id=actor.organization_id,
                               source_order_ids=[], source_revision="platform", **values)
    repo.create(db, t.customer_address, customer_id=row["id"], address=values["address"])
    audit(db, actor, "customer.create", row["id"])
    return row


def link_identity(db: Connection, actor: Actor, customer_id: str, user_id: str) -> RowMapping:
    """Record an administrator's customer identity attestation.

    Record the link and audit the verification in the same transaction.

    Args:
        db: Connection in the caller's transaction.
        actor: Acting user's current organization membership.
        customer_id: Customer ID in the acting organization.
        user_id: Existing account to link to that customer.

    Returns:
        The verified identity row, including the attesting actor.

    Raises:
        HTTPException: If the actor lacks administrator permission (403), the
            customer or account is unavailable (404), or the link conflicts (409).
    """
    permit(actor, ADMINS)
    scoped(db, actor, retail.customer, customer_id)
    if rows.one(db, t.user, id=user_id) is None:
        raise HTTPException(404, "Account not found")
    try:
        with db.begin_nested():
            row = repo.create_resource(db, t.customer_identity, organization_id=actor.organization_id,
                                       customer_id=customer_id, user_id=user_id, verified_by=actor.user_id)
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise HTTPException(409, "Customer or account is already verified for this organization") from None
        raise
    audit(db, actor, "customer.verify", customer_id, user_id=user_id)
    return row


def create_conversation(db: Connection, actor: Actor, subject: str, customer_id: str | None) -> RowMapping:
    """Create and audit a conversation in the acting organization.

    Args:
        db: Connection in the caller's transaction.
        actor: Acting user's current organization membership.
        subject: Validated conversation subject.
        customer_id: Optional customer ID belonging to this organization.

    Returns:
        The inserted conversation row.

    Raises:
        HTTPException: If write permission is missing (403) or the supplied
            customer is unavailable in this organization (404).
    """
    permit(actor, WRITERS)
    if customer_id is not None:
        scoped(db, actor, retail.customer, customer_id)
    row = repo.create_resource(db, t.conversation, organization_id=actor.organization_id, created_by=actor.user_id,
                               subject=subject, customer_id=customer_id)
    audit(db, actor, "conversation.create", row["id"])
    return row


def create_message(db: Connection, actor: Actor, conversation_id: str, body: str) -> RowMapping:
    """Insert a message attributed to the acting organization member.

    Args:
        db: Connection in the caller's transaction.
        actor: Acting user's current organization membership.
        conversation_id: Parent conversation ID in this organization.
        body: Validated message text.

    Returns:
        The inserted message row.

    Raises:
        HTTPException: If write permission is missing (403) or the conversation
            is unavailable in this organization (404).
    """
    permit(actor, WRITERS)
    scoped(db, actor, t.conversation, conversation_id)
    return repo.create_resource(db, t.message, organization_id=actor.organization_id,
                                conversation_id=conversation_id, author_id=actor.user_id, body=body)


def create_ticket(db: Connection, actor: Actor, values: dict[str, Any]) -> RowMapping:
    """Open and audit a support ticket in the acting organization.

    When a linked conversation has a customer, inherit that customer and reject
    a conflicting explicit customer. Both references must stay within the organization.

    Args:
        db: Connection in the caller's transaction.
        actor: Acting user's current organization membership.
        values: Validated subject, description, and nullable customer and conversation IDs.

    Returns:
        The inserted ticket row with open status.

    Raises:
        HTTPException: If write permission is missing (403), a referenced resource
            is unavailable (404), or the customer conflicts with the conversation (422).
    """
    permit(actor, WRITERS)
    if values["conversation_id"] is not None:
        thread = scoped(db, actor, t.conversation, values["conversation_id"])
        if thread["customer_id"] is not None:
            if values["customer_id"] not in (None, thread["customer_id"]):
                raise HTTPException(422, "Ticket customer differs from conversation customer")
            values = {**values, "customer_id": thread["customer_id"]}
    if values["customer_id"] is not None:
        scoped(db, actor, retail.customer, values["customer_id"])
    row = repo.create_resource(db, t.ticket, organization_id=actor.organization_id,
                               created_by=actor.user_id, status="open", **values)
    audit(db, actor, "ticket.create", row["id"])
    return row


def update_ticket(db: Connection, actor: Actor, ticket_id: str, values: dict[str, Any]) -> RowMapping:
    """Update an organization ticket and audit the fields written.

    Args:
        db: Connection in the caller's transaction.
        actor: Acting user's current organization membership.
        ticket_id: Ticket ID in the acting organization.
        values: Validated ticket changes. An empty mapping leaves the row intact.

    Returns:
        The ticket row after the update, or the existing row for an empty change.

    Raises:
        HTTPException: If write permission is missing (403) or the ticket is
            unavailable in this organization (404).
    """
    permit(actor, WRITERS)
    previous = scoped(db, actor, t.ticket, ticket_id)
    if not values:
        return previous
    rows.change(db, t.ticket, {"id": ticket_id, "organization_id": actor.organization_id}, **values)
    audit(db, actor, "ticket.update", ticket_id, fields=sorted(values))
    return scoped(db, actor, t.ticket, ticket_id)
