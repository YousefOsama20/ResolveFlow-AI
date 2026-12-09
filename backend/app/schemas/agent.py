"""Validate the first agent execution endpoint's request and response."""

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from backend.app.schemas.knowledge import EvidenceHit
from backend.app.schemas.nlp import EntityName, ResolveFlowIntent
from backend.app.schemas.retail import Identifier, Input
from backend.app.services.agent_graph import OrderEvidence, Status, Workflow
from backend.app.services.nlp import MAX_MESSAGE_CHARS


class AgentRequest(Input):
    """Accept one customer message associated with a tenant conversation."""

    conversation_id: Identifier
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        max_length=MAX_MESSAGE_CHARS,
    )


class AgentResult(BaseModel):
    """Expose a single turn's status, read-only evidence, and response."""

    execution_id: str
    conversation_id: str
    workflow: Workflow
    status: Status
    intent: ResolveFlowIntent | None = None
    response: str
    missing_entities: list[EntityName] = Field(default_factory=list)
    citations: list[EvidenceHit] = Field(default_factory=list)
    order_evidence: list[OrderEvidence] = Field(default_factory=list)
    error: str | None = None
