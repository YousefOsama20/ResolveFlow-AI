"""Expose the read-only LangGraph agent for authenticated tenant conversations."""

import os
from collections.abc import Iterator
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException

from backend.app.api.v1.endpoints.platform import Actor
from backend.app.api.v1.endpoints.retail import DB
from backend.app.schemas.agent import AgentRequest, AgentResult
from backend.app.services.agent import execute
from backend.app.services.embeddings import configured_provider
from backend.app.services.nlp import NlpProvider
from backend.app.services.openrouter_nlp import OpenRouterNlpProvider

router = APIRouter(prefix="/agents", tags=["agents"])


def nlp_provider() -> Iterator[NlpProvider]:
    """Yield an OpenRouter classifier backed by a request-scoped HTTP client.

    Yields:
        The configured provider until the request finishes.

    Raises:
        HTTPException: If the API key or model ID is missing.
    """
    with httpx.Client() as client:
        try:
            provider = OpenRouterNlpProvider(
                client, os.getenv("OPENROUTER_API_KEY", ""), os.getenv("NLP_OPENROUTER_MODEL", "meta/muse-ember-1.1:free"),
            )
        except ValueError as exc:
            raise HTTPException(503, "The agent NLP provider is unavailable") from exc
        yield provider


@router.post("/execute", response_model=AgentResult)
def execute_turn(
    request: AgentRequest, db: DB, actor: Actor,
    provider: Annotated[NlpProvider, Depends(nlp_provider, scope="function")],
) -> AgentResult:
    """Execute a single read-only turn and return its outcome and evidence."""
    return execute(db, actor, request, provider, configured_provider)
