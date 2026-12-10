"""Define staff-facing conversation memory and handoff payloads."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from backend.app.schemas.agent import AgentResult
from backend.app.schemas.nlp import NlpEntities
from backend.app.schemas.platform import Conversation, Message
from backend.app.schemas.retail import Input


class HandoffInput(Input):
    """Accept the employee's reason for taking over the conversation."""

    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(max_length=500)


class StoredTurnResult(AgentResult):
    """Extend the turn outcome with unverified entities extracted from the message."""

    extracted_entities: NlpEntities | None = None


class RecentAgentTurn(BaseModel):
    """Expose one timestamped interaction, its verified identity, and the agent outcome."""

    customer_message: str
    verified_customer_id: str | None
    result: StoredTurnResult
    created_at: datetime


class ConversationSummary(BaseModel):
    """Expose the generated summary, with a null body before any recorded turns."""

    conversation_id: str
    body: str | None


class HandoffContext(BaseModel):
    """Give the assigned employee the latest transcript, summary, and evidence."""

    conversation: Conversation
    summary: ConversationSummary
    recent_messages: list[Message]
    recent_agent_turns: list[RecentAgentTurn]
