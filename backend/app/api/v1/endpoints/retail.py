"""Expose retail routes, request transactions, and customer authentication."""

import os
from collections.abc import Iterator, Sequence
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from backend.app.models import tables as t
from backend.app.repositories import retail as repo
from backend.app.schemas import retail as schema
from backend.app.services import retail as service
from backend.app.services.security import verify

router = APIRouter()


def connection(request: Request) -> Iterator[Connection]:
    """Manage the database transaction for a request.

    Args:
        request: Request whose application state holds the engine.

    Yields:
        A connection in a transaction that commits on success and rolls
        back if an exception leaves the context.
    """
    with request.app.state.engine.begin() as db:
        yield db


DB = Annotated[Connection, Depends(connection, scope="function")]


def customer(
    db: DB,
    authorization: Annotated[str | None, Header()] = None,
    organization_id: Annotated[str | None, Header(alias="X-Organization-ID", max_length=128)] = None,
) -> str:
    """Resolve a customer from a platform or benchmark bearer token.

    An organization header selects the platform identity flow. Without it,
    benchmark authentication requires ENABLE_BENCHMARK_AUTH=true and a
    customer in the benchmark organization.

    Args:
        db: Connection in the request transaction.
        authorization: Bearer header carrying a platform access JWT or benchmark token.
        organization_id: Optional organization ID from X-Organization-ID.

    Returns:
        The independently verified organization customer ID or an eligible sandbox ID.

    Raises:
        HTTPException: If credentials or the sandbox customer are invalid (401),
            the organization identity is unverified (403), or signing is unavailable (503).
    """
    from backend.app.models.platform import BENCHMARK_ORG
    from backend.app.services import auth

    if organization_id:
        claims = auth.authenticate(db, authorization)
        return auth.verified_customer(db, claims, organization_id)
    if (os.getenv("ENABLE_BENCHMARK_AUTH") != "true" or not authorization
            or not authorization.startswith("Bearer ") or len(authorization) > 1024):
        raise HTTPException(401, "Verified customer bearer token required")
    customer_id = verify("customer", authorization[7:])
    if not isinstance(customer_id, str) or repo.one(db, t.customer, id=customer_id, organization_id=BENCHMARK_ORG) is None:
        raise HTTPException(401, "Invalid benchmark customer")
    return customer_id


Actor = Annotated[str, Depends(customer)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


@router.get("/health", response_model=schema.Health)
def health(db: DB) -> dict[str, Literal['ok']]:
    """Probe database connectivity.

    Args:
        db: Connection in the request transaction.

    Returns:
        A status of ok after the database answers SELECT 1.

    Raises:
        SQLAlchemyError: If the probe fails.
    """
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@router.get("/customers/me", response_model=schema.Customer)
def my_customer(db: DB, actor: Actor) -> RowMapping:
    """Read the authenticated customer's profile.

    Args:
        db: Connection in the request transaction.
        actor: Verified retail or benchmark customer ID.

    Returns:
        The caller's customer row.

    Raises:
        HTTPException: If the customer profile is unavailable (404).
    """
    return customer_details(actor, db, actor)


@router.get("/customers/me/orders", response_model=list[schema.Order])
def my_orders(db: DB, actor: Actor, offset: Offset = 0, limit: Limit = 25) -> Sequence[RowMapping]:
    """List orders owned by the authenticated customer.

    Args:
        db: Connection in the request transaction.
        actor: Verified retail or benchmark customer ID.
        offset: Number of matching rows to skip.
        limit: Page size from 1 to 100.

    Returns:
        A page of the caller's orders in order ID order.

    Raises:
        HTTPException: If the customer profile is unavailable (404).
    """
    return customer_orders(actor, db, actor, offset, limit)


@router.get("/customers/{customer_id}", response_model=schema.Customer)
def customer_details(customer_id: str, db: DB, actor: Actor) -> RowMapping:
    """Fetch the authenticated customer's profile.

    Args:
        customer_id: Requested customer ID.
        db: Connection in the request transaction.
        actor: Authenticated customer ID.

    Returns:
        The matching customer row.

    Raises:
        HTTPException: If the customer is missing or does not match the actor (404).
    """
    return service.owned_customer(db, actor, customer_id)


@router.get("/customers/{customer_id}/orders", response_model=list[schema.Order])
def customer_orders(customer_id: str, db: DB, actor: Actor, offset: Offset = 0, limit: Limit = 25) -> Sequence[RowMapping]:
    """List orders for the authenticated customer.

    Args:
        customer_id: Requested customer ID.
        db: Connection in the request transaction.
        actor: Authenticated customer ID.
        offset: Number of matching rows to skip.
        limit: Maximum rows to return, from 1 to 100.

    Returns:
        A page of orders in order ID order.

    Raises:
        HTTPException: If the customer is missing or does not match the actor (404).
    """
    service.owned_customer(db, actor, customer_id)
    return repo.many(db, t.order, offset, limit, customer_id=customer_id)


@router.get("/orders/{order_id}", response_model=schema.Order)
def get_order(order_id: str, db: DB, actor: Actor) -> RowMapping:
    """Fetch an order owned by the authenticated customer.

    Args:
        order_id: Requested order ID.
        db: Connection in the request transaction.
        actor: Authenticated customer ID.

    Returns:
        The matching order row.

    Raises:
        HTTPException: If the order is missing or belongs to another customer (404).
    """
    return service.owned_order(db, actor, order_id)


@router.get("/orders/{order_id}/items", response_model=list[schema.Item])
def order_items(order_id: str, db: DB, actor: Actor, offset: Offset = 0, limit: Limit = 25) -> Sequence[RowMapping]:
    """List items from an owned order.

    Args:
        order_id: Requested order ID.
        db: Connection in the request transaction.
        actor: Authenticated customer ID.
        offset: Number of matching rows to skip.
        limit: Maximum rows to return, from 1 to 100.

    Returns:
        A page of items in their original order positions.

    Raises:
        HTTPException: If the order is missing or belongs to another customer (404).
    """
    service.owned_order(db, actor, order_id)
    return repo.many(db, t.order_item, offset, limit, order_id=order_id)


@router.get("/products", response_model=list[schema.Product])
def products(db: DB, offset: Offset = 0, limit: Limit = 25) -> Sequence[RowMapping]:
    """List products from the retail benchmark.

    Args:
        db: Connection in the request transaction.
        offset: Number of matching rows to skip.
        limit: Maximum rows to return, from 1 to 100.

    Returns:
        A page of retail products ordered by product ID.
    """
    return repo.many(db, t.product, offset, limit)


@router.get("/products/{product_id}", response_model=schema.ProductDetail)
def product(product_id: str, db: DB, offset: Offset = 0, limit: Limit = 25) -> dict[str, Any]:
    """Fetch a retail product with a page of its variants.

    Args:
        product_id: Retail benchmark product ID.
        db: Connection in the request transaction.
        offset: Number of matching rows to skip.
        limit: Maximum rows to return, from 1 to 100.

    Returns:
        The product row with variants ordered by variant ID.

    Raises:
        HTTPException: If the retail product is missing (404).
    """
    row = repo.one(db, t.product, id=product_id)
    service.require(row is not None, "Product not found", 404)
    return {**cast(RowMapping, row), "variants": repo.many(db, t.variant, offset, limit, product_id=product_id)}


@router.get("/catalog/products", response_model=list[schema.CatalogProduct])
def catalog(db: DB, offset: Offset = 0, limit: Limit = 25) -> Sequence[RowMapping]:
    """List products from the external Electronics catalog.

    Args:
        db: Connection in the request transaction.
        offset: Number of matching rows to skip.
        limit: Maximum rows to return, from 1 to 100.

    Returns:
        A page of external products ordered by parent ASIN.
    """
    return repo.many(db, t.catalog, offset, limit)


@router.get("/catalog/search", response_model=list[schema.CatalogProduct])
def search_catalog(
    request: Request, db: DB, q: Annotated[str, Query(min_length=1, max_length=200)],
    offset: Offset = 0, limit: Limit = 25,
) -> list[dict[str, Any]]:
    """Search public Electronics products by relevance.

    Read the page from Redis when available. Otherwise query PostgreSQL and
    attempt to cache the serialized page for 60 seconds.

    Args:
        request: Request whose application state holds the optional Redis client.
        db: Connection in the request transaction.
        q: Search text with 1 to 200 characters.
        offset: Number of matching rows to skip.
        limit: Page size from 1 to 100.

    Returns:
        Serialized public catalog products ranked by relevance and then ID.
    """
    from backend.app.services.cache import public_search

    return public_search(
        request.app.state.redis, q, offset, limit,
        lambda: [schema.CatalogProduct.model_validate(row).model_dump(mode="json")
                 for row in repo.search_catalog(db, q, offset, limit)],
    )


@router.get("/catalog/products/{product_id}", response_model=schema.CatalogProduct)
def catalog_product(product_id: str, db: DB) -> RowMapping:
    """Fetch an Electronics catalog entry by parent ASIN.

    Args:
        product_id: Parent ASIN in the external catalog.
        db: Connection in the request transaction.

    Returns:
        The matching external catalog row.

    Raises:
        HTTPException: If the catalog product is missing (404).
    """
    row = repo.one(db, t.catalog, id=product_id)
    service.require(row is not None, "Catalog product not found", 404)
    return cast(RowMapping, row)


@router.get("/policies", response_model=list[schema.Policy])
def policies(db: DB, offset: Offset = 0, limit: Limit = 25) -> Sequence[RowMapping]:
    """List retail policy documents.

    Args:
        db: Connection in the request transaction.
        offset: Number of matching rows to skip.
        limit: Maximum rows to return, from 1 to 100.

    Returns:
        A page of full policy documents ordered by document ID.
    """
    return repo.many(db, t.policy_document, offset, limit)


@router.post("/orders/{order_id}/actions/preview", response_model=schema.Preview)
def preview_order(order_id: str, payload: schema.OrderAction, db: DB, actor: Actor) -> dict[str, Any]:
    """Preview a proposed order action.

    Persist a one-time approval tied to the proposed request and current state.

    Args:
        order_id: Requested order ID.
        payload: Proposed action-specific fields.
        db: Connection in the request transaction.
        actor: Verified retail or benchmark customer ID.

    Returns:
        Preview details and a confirmation token valid for ten minutes.

    Raises:
        HTTPException: If the order is unavailable (404), the action is ineligible
            (409), or signing credentials are unavailable (503).
    """
    return service.order_action(db, actor, order_id, payload.model_dump(mode="json"))


@router.post("/orders/{order_id}/actions", response_model=schema.Order)
def update_order(order_id: str, payload: schema.Confirmation, db: DB, actor: Actor, key: Key) -> dict[str, Any]:
    """Apply a confirmed order action.

    The change and audit record use the same request transaction.

    Args:
        order_id: Requested order ID.
        payload: Original action, explicit confirmation, and preview token.
        db: Connection in the request transaction.
        actor: Authenticated customer ID.
        key: Customer-scoped Idempotency-Key header.

    Returns:
        The resulting order, including the saved result on replay.

    Raises:
        HTTPException: If the order is missing or belongs to another customer (404),
            confirmation or eligibility checks fail (409), or signing credentials
            are unavailable (503).
    """
    return service.order_action(db, actor, order_id, payload.action.model_dump(mode="json"), payload.confirmation_token, key)


@router.post("/customers/{customer_id}/address/preview", response_model=schema.Preview)
def preview_address(customer_id: str, payload: schema.Address, db: DB, actor: Actor) -> dict[str, Any]:
    """Preview a proposed default address change.

    Persist a one-time approval tied to the proposed request and current state.

    Args:
        customer_id: Requested customer ID.
        payload: Proposed address fields.
        db: Connection in the request transaction.
        actor: Verified retail or benchmark customer ID.

    Returns:
        Preview details and a confirmation token valid for ten minutes.

    Raises:
        HTTPException: If the customer is unavailable (404), signing credentials are unavailable (503).
    """
    return service.address_action(db, actor, customer_id, payload.model_dump(mode="json"))


@router.patch("/customers/{customer_id}/address", response_model=schema.Customer)
def update_address(customer_id: str, payload: schema.AddressConfirmation, db: DB, actor: Actor, key: Key) -> dict[str, Any]:
    """Apply a confirmed default address change.

    The change and audit record use the same request transaction.

    Args:
        customer_id: Requested customer ID.
        payload: Previewed address, explicit confirmation, and preview token.
        db: Connection in the request transaction.
        actor: Authenticated customer ID.
        key: Customer-scoped Idempotency-Key header.

    Returns:
        The resulting customer profile, including the saved result on replay.

    Raises:
        HTTPException: If the customer is missing or does not match the actor (404),
            confirmation or eligibility checks fail (409), or signing credentials
            are unavailable (503).
    """
    return service.address_action(db, actor, customer_id, payload.address.model_dump(mode="json"), payload.confirmation_token, key)


@router.get("/customers/{customer_id}/payment-methods", response_model=list[schema.PaymentReference])
def payment_methods(customer_id: str, db: DB, actor: Actor, offset: Offset = 0, limit: Limit = 25) -> Sequence[RowMapping]:
    """List payment references for the authenticated customer.

    Args:
        customer_id: Requested customer ID.
        db: Connection in the request transaction.
        actor: Authenticated customer ID.
        offset: Number of matching rows to skip.
        limit: Maximum rows to return, from 1 to 100.

    Returns:
        A page of methods ordered by ID. The response exposes IDs and kinds.

    Raises:
        HTTPException: If the customer is missing or does not match the actor (404).
    """
    service.owned_customer(db, actor, customer_id)
    return repo.many(db, t.payment_method, offset, limit, customer_id=customer_id)


@router.get("/orders/{order_id}/payments", response_model=list[schema.TransactionReference])
@router.get("/orders/{order_id}/payment-history", response_model=list[schema.TransactionReference])
def payment_history(order_id: str, db: DB, actor: Actor, offset: Offset = 0, limit: Limit = 25) -> Sequence[RowMapping]:
    """List simulated payments and refunds for an owned order.

    Args:
        order_id: Requested order ID.
        db: Connection in the request transaction.
        actor: Authenticated customer ID.
        offset: Number of matching rows to skip.
        limit: Maximum rows to return, from 1 to 100.

    Returns:
        A page of payment history in transaction position order.

    Raises:
        HTTPException: If the order is missing or belongs to another customer (404).
    """
    service.owned_order(db, actor, order_id)
    return repo.many(db, t.payment_transaction, offset, limit, order_id=order_id)

@router.get("/products/{product_id}/variants", response_model=list[schema.Variant])
def variants(product_id: str, db: DB, offset: Offset = 0, limit: Limit = 25) -> Sequence[RowMapping]:
    """List variants for a retail product.

    Args:
        product_id: Retail product ID.
        db: Connection in the request transaction.
        offset: Number of matching rows to skip.
        limit: Page size from 1 to 100.

    Returns:
        A page of variants ordered by ID.

    Raises:
        HTTPException: If the product is unavailable (404).
    """
    service.require(repo.one(db, t.product, id=product_id) is not None, "Product not found", 404)
    return repo.many(db, t.variant, offset, limit, product_id=product_id)


@router.get("/orders/{order_id}/fulfillments", response_model=list[schema.Fulfillment])
def fulfillments(order_id: str, db: DB, actor: Actor, offset: Offset = 0, limit: Limit = 25) -> Sequence[RowMapping]:
    """List fulfillment records for an owned order.

    Args:
        order_id: Requested order ID.
        db: Connection in the request transaction.
        actor: Verified retail or benchmark customer ID.
        offset: Number of matching rows to skip.
        limit: Page size from 1 to 100.

    Returns:
        A page of tracking and item identifiers ordered by fulfillment position.

    Raises:
        HTTPException: If the order is missing or belongs to another customer (404).
    """
    service.owned_order(db, actor, order_id)
    return repo.many(db, t.fulfillment, offset, limit, order_id=order_id)


@router.post("/orders/{order_id}/cancel", response_model=schema.Order)
def cancel_order(order_id: str, payload: schema.Confirmation, db: DB, actor: Actor, key: Key) -> dict[str, Any]:
    """Confirm a previewed cancellation.

    A pending order is cancelled and any outstanding simulated payments are refunded.

    Args:
        order_id: Requested order ID.
        payload: Confirmed cancel action with its preview token.
        db: Connection in the request transaction.
        actor: Verified retail or benchmark customer ID.
        key: Customer-scoped Idempotency-Key header.

    Returns:
        The resulting order, or the stored result for an idempotent replay.

    Raises:
        HTTPException: If the action kind differs (422), the order is unavailable
            (404), confirmation or eligibility fails (409), or signing is unavailable (503).
    """
    service.require(payload.action.action == "cancel", "Expected a cancel action", 422)
    return update_order(order_id, payload, db, actor, key)


@router.patch("/orders/{order_id}/address", response_model=schema.Order)
def change_order_address(order_id: str, payload: schema.Confirmation, db: DB, actor: Actor, key: Key) -> dict[str, Any]:
    """Confirm a previewed shipping-address change.

    Apply the previewed address to a pending order.

    Args:
        order_id: Requested order ID.
        payload: Confirmed shipping_address action with its preview token.
        db: Connection in the request transaction.
        actor: Verified retail or benchmark customer ID.
        key: Customer-scoped Idempotency-Key header.

    Returns:
        The resulting order, or the stored result for an idempotent replay.

    Raises:
        HTTPException: If the action kind differs (422), the order is unavailable
            (404), confirmation or eligibility fails (409), or signing is unavailable (503).
    """
    service.require(payload.action.action == "shipping_address", "Expected a shipping_address action", 422)
    return update_order(order_id, payload, db, actor, key)


@router.post("/orders/{order_id}/returns", response_model=schema.Order)
def request_return(order_id: str, payload: schema.Confirmation, db: DB, actor: Actor, key: Key) -> dict[str, Any]:
    """Confirm a previewed return request.

    Record the return request for a delivered order.

    Args:
        order_id: Requested order ID.
        payload: Confirmed return action with its preview token.
        db: Connection in the request transaction.
        actor: Verified retail or benchmark customer ID.
        key: Customer-scoped Idempotency-Key header.

    Returns:
        The resulting order, or the stored result for an idempotent replay.

    Raises:
        HTTPException: If the action kind differs (422), the order is unavailable
            (404), confirmation or eligibility fails (409), or signing is unavailable (503).
    """
    service.require(payload.action.action == "return", "Expected a return action", 422)
    return update_order(order_id, payload, db, actor, key)


@router.post("/orders/{order_id}/exchanges", response_model=schema.Order)
def request_exchange(order_id: str, payload: schema.Confirmation, db: DB, actor: Actor, key: Key) -> dict[str, Any]:
    """Confirm a previewed exchange request.

    Record the exchange request for a delivered order.

    Args:
        order_id: Requested order ID.
        payload: Confirmed exchange action with its preview token.
        db: Connection in the request transaction.
        actor: Verified retail or benchmark customer ID.
        key: Customer-scoped Idempotency-Key header.

    Returns:
        The resulting order, or the stored result for an idempotent replay.

    Raises:
        HTTPException: If the action kind differs (422), the order is unavailable
            (404), confirmation or eligibility fails (409), or signing is unavailable (503).
    """
    service.require(payload.action.action == "exchange", "Expected an exchange action", 422)
    return update_order(order_id, payload, db, actor, key)
