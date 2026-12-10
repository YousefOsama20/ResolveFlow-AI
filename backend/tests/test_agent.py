"""Verify the first LangGraph workflows against the retail sandbox."""

import os
from collections.abc import Sequence
from typing import Literal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.engine import Engine

from backend.app.api.v1.endpoints import agent as api
from backend.app.main import app
from backend.app.models import platform as platform_models
from backend.app.models import tables as retail
from backend.app.repositories import platform as repo
from backend.app.repositories.knowledge import refresh_evidence
from backend.app.schemas.knowledge import EvidenceHit
from backend.app.schemas.nlp import NlpEntities
from backend.app.services.agent_graph import build_read_graph
from backend.app.services.auth import Actor, login, register
from backend.app.services.embeddings import configured_provider
from backend.app.services.openrouter_nlp import NlpProviderError
from backend.app.services.platform import create_conversation, link_identity
from backend.tests.test_phase1 import postgres, seeded  # noqa: F401 - reuse isolated fixtures
from scripts.embed_knowledge import backfill


class FixtureNlp:
    """Return a controlled label and identifiers for a test request."""

    intent = "ORDER_TRACKING"
    order_id: str | None = None
    tracking_id: str | None = None

    def analyze(self, text: str) -> dict[str, object]:
        """Return a test prediction without contacting a model provider."""
        return {"language": "en", "intent": self.intent, "sentiment": "neutral",
                "entities": {"order_id": self.order_id, "tracking_id": self.tracking_id}}


class FixtureEmbedder:
    """Supply a valid embedding for exercising combined policy retrieval."""

    model_id = "fixture-agent"

    def encode(self, texts: Sequence[str], purpose: Literal["query", "passage"]) -> list[list[float]]:
        """Return one deterministic vector per input."""
        return [[1.0] + [0.0] * 383 for _ in texts]


def test_persistent_memory_handoff_and_resume(seeded: Engine, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """Check persisted follow-ups and explicit staff control across independent client sessions."""
    monkeypatch.setenv("JWT_SECRET", uuid4().hex)
    tenant = platform_models.BENCHMARK_ORG
    password = "temporary memory fixture password"
    with seeded.begin() as db:
        order = db.execute(select(retail.order).limit(1)).mappings().one()
        email = f"memory-{uuid4().hex}@example.com"
        other_email = f"employee-{uuid4().hex}@example.com"
        user_id = register(db, email, password)["id"]
        employee_id = register(db, other_email, password)["id"]
        actor = Actor(user_id, tenant, "owner")
        repo.create(db, platform_models.member, organization_id=tenant, user_id=user_id, role="owner")
        repo.create(db, platform_models.member, organization_id=tenant, user_id=employee_id, role="agent")
        other_tenant = repo.create_resource(db, platform_models.organization, name="Memory isolation fixture")["id"]
        repo.create(db, platform_models.member, organization_id=other_tenant, user_id=user_id, role="owner")
        conversation_id = create_conversation(db, actor, "Tracking follow-up", order["customer_id"])["id"]
        link_identity(db, actor, order["customer_id"], user_id)
        headers = {"Authorization": f"Bearer {login(db, email, password)['access_token']}", "X-Organization-ID": tenant}
        staff = {"Authorization": f"Bearer {login(db, other_email, password)['access_token']}", "X-Organization-ID": tenant}

    provider = FixtureNlp()
    provider.order_id = order["id"]
    endpoint = f"/api/v1/conversations/{conversation_id}"
    agent_url = "/api/v1/agents/execute"
    follow_up = {"conversation_id": conversation_id, "message": "And when will it arrive?"}
    try:
        app.dependency_overrides[api.nlp_provider] = lambda: provider
        with TestClient(app) as client:
            first = client.post(agent_url, json={**follow_up, "message": f"Track {order['id']}."}, headers=headers)
            assert first.status_code == 200, first.text
            assert first.json()["status"] == "completed"
        provider.order_id = None
        provider.intent = "UNKNOWN"
        with TestClient(app) as client:
            second = client.post(agent_url, json=follow_up, headers=headers)
            assert second.status_code == 200, second.text
            assert second.json()["order_evidence"][0]["order_id"] == order["id"]
            assert second.json()["missing_entities"] == []
            history = client.get(endpoint + "/agent-turns", headers=headers)
            assert history.status_code == 200, history.text
            assert [row["customer_message"] for row in history.json()] == [follow_up["message"], f"Track {order['id']}."]
            assert client.get(endpoint + "/agent-turns", headers={**headers, "X-Organization-ID": other_tenant}).status_code == 404
            assert client.get(endpoint + "/summary", headers={**headers, "X-Organization-ID": other_tenant}).status_code == 404
            takeover = client.post(endpoint + "/handoff", json={"reason": "Customer requested an employee"}, headers=headers)
            assert takeover.status_code == 200, takeover.text
            package = takeover.json()
            assert package["conversation"]["status"] == "HUMAN_ASSIGNED"
            assert package["conversation"]["assigned_to"] == user_id
            assert package["recent_agent_turns"][0]["verified_customer_id"] == order["customer_id"]
            assert "Customer statement: And when will it arrive?" in package["summary"]["body"]
            assert f"Verified evidence: Order {order['id']}" in package["summary"]["body"]
            app.dependency_overrides[api.nlp_provider] = FailingNlp
            assert client.post(agent_url, json=follow_up, headers=headers).status_code == 409
            assert client.post(endpoint + "/resume", headers=staff).status_code == 403
            assert client.delete(endpoint + "/agent-memory", headers=staff).status_code == 403
            assert client.post(endpoint + "/resume", headers=headers).json()["status"] == "ACTIVE"
            assert client.delete(endpoint + "/agent-memory", headers=headers).status_code == 204
            assert client.get(endpoint + "/summary", headers=headers).json()["body"] is None
            app.dependency_overrides[api.nlp_provider] = lambda: provider
            provider.intent = "ORDER_TRACKING"
            assert client.post(agent_url, json=follow_up, headers=headers).json()["status"] == "needs_input"
            assert client.get(endpoint, headers=headers).json()["status"] == "WAITING_FOR_CUSTOMER"
    finally:
        app.dependency_overrides.pop(api.nlp_provider, None)
        with seeded.begin() as db:
            db.execute(delete(platform_models.customer_identity).filter_by(organization_id=tenant, user_id=user_id))


def test_agent_tracking_policy_and_denial(seeded: Engine, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """Exercise the endpoint with a verified customer, policy citation, and blocked mutation.

    Args:
        seeded: Isolated PostgreSQL engine populated with benchmark records.
        monkeypatch: Fixture for substituting test NLP and embedding providers.
    """
    monkeypatch.setenv("JWT_SECRET", uuid4().hex)
    organization_id = platform_models.BENCHMARK_ORG
    password = "temporary agent fixture password"
    with seeded.begin() as db:
        order = db.execute(select(retail.order).join(retail.fulfillment).limit(1)).mappings().one()
        tracking_ids = db.scalar(select(retail.fulfillment.c.tracking_ids).where(
            retail.fulfillment.c.order_id == order["id"],
        ).limit(1))
        assert tracking_ids
        tracking_id = tracking_ids[0]
        unrelated = db.scalar(select(retail.order.c.id).where(
            retail.order.c.customer_id != order["customer_id"],
        ).limit(1))
        email = f"agent-{uuid4().hex}@example.com"
        user_id = register(db, email, password)["id"]
        actor = Actor(user_id, organization_id, "owner")
        repo.create(db, platform_models.member, organization_id=organization_id, user_id=user_id, role="owner")
        conversation = create_conversation(db, actor, "Tracking", order["customer_id"])
        access = login(db, email, password)["access_token"]
        refresh_evidence(db, "policy", organization_id)
    provider = FixtureNlp()
    app.dependency_overrides[api.nlp_provider] = lambda: provider
    monkeypatch.setattr(api, "configured_provider", FixtureEmbedder)
    headers = {"Authorization": f"Bearer {access}", "X-Organization-ID": organization_id}
    request = {"conversation_id": conversation["id"], "message": "Where is my package?"}
    url = "/api/v1/agents/execute"
    try:
        with TestClient(app) as client:
            assert client.post(url, json=request).status_code == 401
            assert client.post(url, json=request, headers={**headers, "X-Organization-ID": "wrong"}).status_code == 404
            denied = client.post(url, json=request, headers=headers)
            assert denied.status_code == 200, denied.text
            assert denied.json()["status"] == "denied"
            with seeded.begin() as db:
                link_identity(db, actor, order["customer_id"], user_id)
            assert client.post(url, json=request, headers=headers).json()["missing_entities"] == ["order_id"]
            provider.order_id = unrelated
            assert client.post(url, json=request, headers=headers).json()["status"] == "needs_input"
            assert client.post(url, json={**request, "message": f"Track {unrelated}."},
                               headers=headers).json()["status"] == "not_found"
            provider.order_id = order["id"]
            tracked = client.post(url, json={**request, "message": f"Track {order['id']}."}, headers=headers).json()
            assert tracked["status"] == "completed"
            assert tracked["order_evidence"][0]["order_id"] == order["id"]
            assert "address" not in tracked["order_evidence"][0]
            provider.order_id = None
            provider.tracking_id = tracking_id
            by_tracking_id = client.post(
                url, json={**request, "message": f"Track parcel {tracking_id}."}, headers=headers,
            ).json()
            assert by_tracking_id["status"] == "completed"
            assert by_tracking_id["order_evidence"][0]["order_id"] == order["id"]
            provider.intent = "ORDER_CANCELLATION"
            assert client.post(url, json=request, headers=headers).json()["status"] == "unsupported"
            provider.intent = "POLICY_QUESTION"
            policy = client.post(url, json={**request, "message": "cancel pending order"}, headers=headers).json()
            assert policy["status"] == "completed"
            assert policy["citations"][0]["source_url"] in policy["response"]
    finally:
        app.dependency_overrides.pop(api.nlp_provider, None)

    with seeded.begin() as db:
        current = db.scalar(select(retail.order.c.status).filter_by(id=order["id"]))
        log = db.execute(select(platform_models.tool_call).filter_by(execution_id=tracked["execution_id"])).mappings().one()
        assert current == order["status"]
        assert log["result"]["found"]
        assert log["arguments"] == {"identifier_type": "order_id"}


class FailingNlp:
    """Model an unavailable provider without making an external call."""

    def analyze(self, text: str) -> dict[str, object]:
        """Raise the same sanitized error produced by the provider adapter."""
        raise NlpProviderError("Fixture provider unavailable")


def test_agent_classification_failure_stops_before_tools() -> None:
    """Ensure classification failure terminates the turn before any lookup."""
    def reject_order(customer_id: str, entities: NlpEntities) -> None:
        """Fail if order lookup occurs after failed classification."""
        pytest.fail("Order tool ran after classification failed")

    def reject_policy(query: str) -> list[EvidenceHit]:
        """Fail if policy lookup occurs after failed classification."""
        pytest.fail("Policy tool ran after classification failed")

    graph = build_read_graph(FailingNlp(), reject_order, reject_policy)
    result = graph.invoke({"messages": ["Where is my order?"]})
    assert result["workflow"] == "classification_error"
    assert result["workflow_status"] == "failed"
    assert result["error"] == "nlp_prediction_failed"


@pytest.mark.parametrize(("retrieval_failure", "expected_status"), [(False, "not_found"), (True, "failed")])
def test_agent_handles_missing_policy_evidence(retrieval_failure: bool, expected_status: str) -> None:
    """Ensure absent or unavailable policy evidence produces a safe response."""
    provider = FixtureNlp()
    provider.intent = "POLICY_QUESTION"

    def lookup_policy(query: str) -> list[EvidenceHit]:
        """Simulate either no matching policy or a retrieval outage."""
        if retrieval_failure:
            raise OSError("Fixture index unavailable")
        return []

    graph = build_read_graph(provider, lambda customer_id, entities: None, lookup_policy)
    result = graph.invoke({"messages": ["Can I return my order?"]})
    assert result["workflow_status"] == expected_status
    assert not result.get("retrieved_documents")
    assert result.get("error") == ("retrieval_unavailable" if retrieval_failure else None)


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_AGENT_TESTS") != "1" or not os.getenv("OPENROUTER_API_KEY", "").strip(),
    reason="Enable explicitly with an OpenRouter key to run billable smoke requests",
)
def test_live_agent_tracking_and_policy(seeded: Engine, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """Exercise the real provider, sandbox order lookup, and local hybrid retrieval.

    Args:
        seeded: Disposable schema populated from the published benchmark.
        monkeypatch: Fixture supplying an independent signing key for local JWTs.
    """
    monkeypatch.setenv("JWT_SECRET", uuid4().hex)
    organization_id = platform_models.BENCHMARK_ORG
    email = f"agent-live-{uuid4().hex}@example.com"
    password = "temporary agent fixture password"
    with seeded.begin() as db:
        linked = select(platform_models.customer_identity.c.customer_id).where(
            platform_models.customer_identity.c.customer_id == retail.order.c.customer_id,
        ).exists()
        order = db.execute(select(retail.order).where(~linked).limit(1)).mappings().one()
        user_id = register(db, email, password)["id"]
        actor = Actor(user_id, organization_id, "owner")
        repo.create(db, platform_models.member, organization_id=organization_id, user_id=user_id, role="owner")
        conversation_id = create_conversation(db, actor, "Live workflow check", order["customer_id"])["id"]
        link_identity(db, actor, order["customer_id"], user_id)
        access = login(db, email, password)["access_token"]
        refresh_evidence(db, "policy", organization_id)
    backfill(seeded, configured_provider(), batch_size=16, kind="policy")
    headers = {"Authorization": f"Bearer {access}", "X-Organization-ID": organization_id}
    url = "/api/v1/agents/execute"
    with TestClient(app) as client:
        track = client.post(url, json={
            "conversation_id": conversation_id,
            "message": f"Please track my package for order {order['id']}.",
        }, headers=headers)
        assert track.status_code == 200, track.text
        assert track.json()["status"] == "completed", track.json().get("error")
        assert track.json()["order_evidence"][0]["status"] == order["status"]
        follow_up = client.post(url, json={
            "conversation_id": conversation_id,
            "message": "\u0641\u064a\u0646 \u0627\u0644\u0637\u0644\u0628 \u0628\u062a\u0627\u0639\u064a\u061f",
        }, headers=headers)
        assert follow_up.status_code == 200, follow_up.text
        assert follow_up.json()["status"] == "needs_input", follow_up.json().get("error")
        assert follow_up.json()["missing_entities"] == ["order_id"]
        policy = client.post(url, json={
            "conversation_id": conversation_id,
            "message": "What is your policy on how to cancel a pending order?",
        }, headers=headers)
        assert policy.status_code == 200, policy.text
        assert policy.json()["status"] == "completed", policy.json().get("error")
        assert any("Cancel pending order" in citation["section"] for citation in policy.json()["citations"])
