"""Verify Phase 2 tenant and session boundaries alongside the Phase 1 API."""

from collections.abc import Mapping
from urllib.parse import quote
from uuid import uuid4

from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy import select
from sqlalchemy.engine import Engine

from backend.app.main import app
from backend.app.models import platform as platform
from backend.app.models import tables as retail
from backend.app.services.security import sign
from backend.tests.test_phase1 import postgres as postgres
from backend.tests.test_phase1 import seeded as seeded


def account(client: TestClient) -> tuple[str, dict[str, str]]:
    """Register and log in a disposable account.

    Args:
        client: Test client connected to the isolated database.

    Returns:
        The account ID and token response.

    Raises:
        AssertionError: If registration or login fails.
    """
    credentials = {"email": f"test-{uuid4().hex}@example.com", "password": "a local integration passphrase"}
    account_result = client.post("/api/v1/auth/register", json=credentials)
    assert account_result.status_code == 201, account_result.text
    session_result = client.post("/api/v1/auth/login", json=credentials)
    assert session_result.status_code == 200, session_result.text
    return account_result.json()["id"], session_result.json()


def bearer(tokens: Mapping[str, str]) -> dict[str, str]:
    """Build an Authorization header from the access token."""
    return {"Authorization": "Bearer " + tokens["access_token"]}


def organization(client: TestClient, tokens: Mapping[str, str]) -> dict[str, str]:
    """Create an organization for the test account.

    Args:
        client: Test client connected to the isolated database.
        tokens: Login response containing the account's access token.

    Returns:
        Authorization and X-Organization-ID headers.

    Raises:
        AssertionError: If organization creation fails.
    """
    headers = bearer(tokens)
    result = client.post("/api/v1/organizations", json={"name": "Test Org"}, headers=headers)
    assert result.status_code == 201, result.text
    return {**headers, "X-Organization-ID": result.json()["id"]}


def test_refresh_rotates_and_logout_revokes(seeded: Engine, monkeypatch: MonkeyPatch) -> None:
    """Verify refresh reuse is rejected and logout invalidates the session immediately."""
    monkeypatch.setenv("JWT_SECRET", uuid4().hex)
    with TestClient(app) as client:
        _, tokens = account(client)
        endpoint = "/api/v1/auth/refresh"
        body = {"refresh_token": tokens["refresh_token"]}
        rotated = client.post(endpoint, json=body)
        assert rotated.status_code == 200, rotated.text
        assert client.post(endpoint, json=body).status_code == 401
        headers = bearer(rotated.json())
        assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
        assert client.get("/api/v1/organizations", headers=headers).status_code == 401
        assert client.post(endpoint, json={"refresh_token": rotated.json()["refresh_token"]}).status_code == 401


def test_conversation_and_ticket_tenant_boundaries(seeded: Engine, monkeypatch: MonkeyPatch) -> None:
    """Check that readers cannot write and other tenants cannot see conversations or tickets."""
    monkeypatch.setenv("JWT_SECRET", uuid4().hex)
    with TestClient(app) as client:
        _, owner = account(client)
        second_user, viewer = account(client)
        first = organization(client, owner)
        second = organization(client, viewer)
        membership = client.post("/api/v1/organization/members", headers=first,
                                 json={"user_id": second_user, "role": "viewer"})
        assert membership.status_code == 201, membership.text
        viewing = {**bearer(viewer), "X-Organization-ID": first["X-Organization-ID"]}
        url = "/api/v1/conversations"
        response = client.post(url, headers=first, json={"subject": "Delivery question"})
        assert response.status_code == 201, response.text
        conversation_id = response.json()["id"]
        conversation_url = url + "/" + conversation_id
        assert client.get(url, headers=viewing).json()[0]["id"] == conversation_id
        assert client.get(conversation_url, headers=second).status_code == 404
        assert client.post(conversation_url + "/messages", headers=viewing, json={"body": "Denied"}).status_code == 403
        assert client.post(conversation_url + "/messages", headers=first, json={"body": "Checking the order"}).status_code == 201
        assert client.get(conversation_url + "/messages", headers=first).json()[0]["body"] == "Checking the order"
        assert client.get(conversation_url + "/messages", headers=second).status_code == 404
        ticket = {"subject": "Delivery", "description": "Investigate delivery", "conversation_id": conversation_id}
        assert client.post("/api/v1/tickets", headers=second, json=ticket).status_code == 404
        created = client.post("/api/v1/tickets", headers=first, json=ticket)
        assert created.status_code == 201, created.text
        assert client.get("/api/v1/tickets", headers=second).json() == []
        ticket_url = "/api/v1/tickets/" + created.json()["id"]
        assert client.patch(ticket_url, headers=second, json={"status": "resolved"}).status_code == 404
        assert client.patch(ticket_url, headers=viewing, json={"status": "resolved"}).status_code == 403
        assert client.patch(ticket_url, headers=first, json={"status": "resolved"}).json()["status"] == "resolved"


def test_verified_customer_requires_admin_and_tenant(seeded: Engine, monkeypatch: MonkeyPatch) -> None:
    """Verify customer self-service requires an administrator-attested link in the selected organization."""
    monkeypatch.setenv("JWT_SECRET", uuid4().hex)
    with TestClient(app) as client:
        _, owner = account(client)
        user_id, user_tokens = account(client)
        staff = organization(client, owner)
        with seeded.begin() as db:
            address = db.execute(select(retail.customer.c.address).limit(1)).scalar_one()
        customer = client.post("/api/v1/customers", headers=staff, json={
            "email": "customer@example.com", "name": {"first_name": "Test", "last_name": "Customer"}, "address": address,
        })
        assert customer.status_code == 201, customer.text
        customer_id = customer.json()["id"]
        customer_headers = {**bearer(user_tokens), "X-Organization-ID": staff["X-Organization-ID"]}
        assert client.get("/api/v1/customers/me", headers=customer_headers).status_code == 403
        url = f"/api/v1/customers/{customer_id}/identity"
        identity = {"user_id": user_id, "identity_verified": True}
        assert client.post(url, headers=customer_headers, json=identity).status_code == 404
        response = client.post(url, headers=staff, json=identity)
        assert response.status_code == 201, response.text
        assert client.get("/api/v1/customers/me", headers=customer_headers).json()["id"] == customer_id
        assert client.get("/api/v1/customers/me/orders", headers=customer_headers).json() == []
        foreign_org = organization(client, user_tokens)
        assert client.get("/api/v1/customers/me", headers=foreign_org).status_code == 403


def test_retail_contract_and_catalog_index(seeded: Engine) -> None:
    """Check dedicated retail routes, catalog search, and one-time approvals.

    Args:
        seeded: Isolated database engine with retail orders and catalog data.
    """
    with seeded.begin() as db:
        order = db.execute(select(retail.order).where(retail.order.c.status == "pending").limit(1)).mappings().one()
        product_id = db.execute(select(retail.product.c.id).limit(1)).scalar_one()
    headers = {"Authorization": "Bearer " + sign("customer", order["customer_id"], 600), "Idempotency-Key": uuid4().hex}
    url = "/api/v1/orders/" + quote(order["id"], safe="")
    with TestClient(app) as client:
        assert client.get("/api/v1/products/" + product_id + "/variants").status_code == 200
        assert client.get("/api/v1/customers/me", headers=headers).json()["id"] == order["customer_id"]
        assert client.get(url + "/fulfillments", headers=headers).status_code == 200
        assert client.get(url + "/payments", headers=headers).status_code == 200
        search = client.get("/api/v1/catalog/search", params={"q": "cable", "limit": 3})
        assert search.status_code == 200, search.text
        assert 1 <= len(search.json()) <= 3
        action = {"action": "cancel", "reason": "no longer needed"}
        preview = client.post(url + "/actions/preview", headers=headers, json=action)
        assert preview.status_code == 200, preview.text
        confirmation = {"action": action, "confirmed": "yes", "confirmation_token": preview.json()["confirmation_token"]}
        result = client.post(url + "/cancel", json=confirmation, headers=headers)
        assert result.status_code == 200, result.text
        assert client.post(url + "/cancel", json=confirmation, headers=headers).json() == result.json()
        second_key = {**headers, "Idempotency-Key": uuid4().hex}
        assert client.post(url + "/cancel", json=confirmation, headers=second_key).status_code == 409
    with seeded.begin() as db:
        assert db.execute(select(platform.approval.c.id).where(
            platform.approval.c.target == order["id"], platform.approval.c.consumed_at.is_not(None)
        )).first()
