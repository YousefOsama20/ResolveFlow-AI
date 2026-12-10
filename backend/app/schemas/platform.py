"""Validate platform requests and describe public response shapes."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, Field, StringConstraints

from backend.app.schemas.retail import Address, Identifier, Input

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]
Status = Literal["open", "pending", "resolved", "closed"]
Role = Literal["owner", "admin", "agent", "viewer"]


class Credentials(Input):
    """Validate the email and password supplied to platform login."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128, repr=False)


class Registration(Credentials):
    """Require a valid email and a registration password of 12 to 128 characters."""

    password: str = Field(min_length=12, max_length=128, repr=False)


class Account(BaseModel):
    """Expose the public account ID and email."""

    id: str
    email: EmailStr


class Refresh(Input):
    """Accept the current refresh token for rotation."""

    refresh_token: str = Field(min_length=1, max_length=2048, repr=False)


class Tokens(BaseModel):
    """Expose a platform access and refresh token pair with the bearer type."""

    access_token: str
    refresh_token: str
    token_type: Literal["bearer"]


class OrganizationInput(Input):
    """Accept the name of a new organization."""

    name: Title


class Organization(BaseModel):
    """Expose an organization and the requesting account's role."""

    id: str
    name: str
    role: Role
    created_at: datetime


class MembershipInput(Input):
    """Accept an existing account ID and an assignable organization role."""

    user_id: Identifier
    role: Literal["admin", "agent", "viewer"]


class Membership(BaseModel):
    """Expose an account's role and membership creation time in an organization."""

    organization_id: str
    user_id: str
    role: Role
    created_at: datetime


class CustomerInput(Input):
    """Accept a customer email, both name fields, and a postal address."""

    email: EmailStr
    name: dict[Literal["first_name", "last_name"], Title] = Field(min_length=2, max_length=2)
    address: Address


class IdentityInput(Input):
    """Require an account ID and an affirmative identity attestation."""

    user_id: Identifier
    identity_verified: Literal[True]


class Identity(BaseModel):
    """Expose the verified account-to-customer link and who attested it."""

    id: str
    organization_id: str
    user_id: str
    customer_id: str
    verified_by: str
    created_at: datetime


class ConversationInput(Input):
    """Accept a subject and an optional customer reference."""

    subject: Title
    customer_id: Identifier | None = None


ConversationStatus = Literal[
    "ACTIVE", "WAITING_FOR_CUSTOMER", "WAITING_FOR_CONFIRMATION", "WAITING_FOR_APPROVAL",
    "HUMAN_ASSIGNED", "RESOLVED", "CLOSED",
]


class Conversation(ConversationInput):
    """Expose a conversation with its organization, creator, and creation time."""

    id: str
    organization_id: str
    created_by: str
    created_at: datetime
    status: ConversationStatus
    assigned_to: str | None
    handoff_reason: str | None


class MessageInput(Input):
    """Accept trimmed message text up to 10,000 characters."""

    body: Body


class Message(MessageInput):
    """Expose a stored message with its parent conversation and author."""

    id: str
    organization_id: str
    conversation_id: str
    author_id: str
    created_at: datetime


class TicketInput(Input):
    """Accept a ticket subject, description, and optional resource links."""

    subject: Title
    description: Body
    conversation_id: Identifier | None = None
    customer_id: Identifier | None = None


class TicketUpdate(Input):
    """Accept one of the supported ticket statuses."""

    status: Status


class Ticket(TicketInput):
    """Expose a ticket with scope, creator, linked records, and status."""

    id: str
    organization_id: str
    created_by: str
    created_at: datetime
    status: Status
