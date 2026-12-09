"""Enforce retail ownership and apply confirmed changes to the simulated store."""

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, cast
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.engine import Connection, RowMapping

from backend.app.models import platform as platform
from backend.app.models import tables as t
from backend.app.repositories import platform as platform_repo
from backend.app.repositories import retail as repo
from backend.app.services.security import digest, sign, verify


def require(condition: object, message: str = "Operation is ineligible", status: int = 409) -> None:
    """Reject an operation when its precondition fails.

    Args:
        condition: Value evaluated for truthiness.
        message: Error detail exposed to the caller.
        status: HTTP status to use when the check fails.

    Raises:
        HTTPException: If condition is falsy.
    """
    if not condition:
        raise HTTPException(status, message)


def owned_customer(db: Connection, actor: str, target: str, lock: bool = False) -> RowMapping:
    """Fetch the authenticated customer's profile.

    Args:
        db: Active database connection.
        actor: Authenticated customer ID.
        target: Requested customer ID.
        lock: Whether to lock the row until the transaction ends.

    Returns:
        The matching customer row.

    Raises:
        HTTPException: If the IDs differ or the customer is missing (404).
    """
    require(actor == target, "Customer not found", 404)
    row = repo.one(db, t.customer, id=target, lock=lock)
    require(row is not None, "Customer not found", 404)
    return cast(RowMapping, row)


def owned_order(db: Connection, actor: str, target: str, lock: bool = False) -> RowMapping:
    """Fetch an order owned by the authenticated customer.

    Args:
        db: Active database connection.
        actor: Authenticated customer ID.
        target: Requested order ID.
        lock: Whether to lock the row until the transaction ends.

    Returns:
        The matching order row.

    Raises:
        HTTPException: If the order is missing or belongs to another customer (404).
    """
    row = repo.one(db, t.order, id=target, customer_id=actor, lock=lock)
    require(row is not None, "Order not found", 404)
    return cast(RowMapping, row)


def preview(db: Connection, actor: str, target: str, payload: dict[str, Any], state: str, **summary: Any) -> dict[str, Any]:
    """Issue a ten-minute token and persist its one-time approval.

    Store the request fingerprint and expiration in the approval table.
    Bind the approval ID and current resource state into the signed token.

    Args:
        db: Connection in the preview transaction.
        actor: Authenticated customer ID.
        target: Order or customer ID.
        payload: JSON-compatible action fields.
        state: Fingerprint of the current resource state.
        **summary: Additional fields to merge into preview details.

    Returns:
        Action details and a token bound to the actor, target, payload, and state.

    Raises:
        HTTPException: If signing credentials are unavailable (503).
        SQLAlchemyError: If the approval insert fails.
    """
    details = {"target": target, **payload, **summary}
    approval_id = uuid4().hex
    platform_repo.create(db, platform.approval, id=approval_id, customer_id=actor, target=target,
                         request_digest=digest([target, payload]),
                         expires_at=datetime.now(timezone.utc) + timedelta(minutes=10))
    token = sign("confirmation", [actor, target, digest(payload), state, approval_id], 600)
    return {"details": details, "confirmation_token": token}


def authorize_write(
    db: Connection, actor: str, target: str, payload: dict[str, Any],
    token: str, key: str | None, state: str,
) -> dict[str, Any] | None:
    """Return a replay result or consume a valid one-time approval.

    For a new request, lock the approval row and check its expiry, fingerprint,
    and consumption status. Mark it consumed in the action transaction so a
    later failure rolls back the consumption with the rest of the change.

    Args:
        db: Connection in the action transaction.
        actor: Authenticated customer ID.
        target: Order or customer ID.
        payload: JSON-compatible action fields.
        token: Confirmation token from a preview.
        key: Customer-scoped idempotency key supplied by the write endpoint.
        state: Fingerprint of the current resource state.

    Returns:
        The saved result for a matching replay, or None for a new write.

    Raises:
        HTTPException: If the key is reused for another request, or the token
            is invalid or out of sync with the request or state, or the approval
            is missing, expired, or already consumed (409).
            Missing signing credentials produce a 503.

    Note:
        A matching replay returns the stored result before checking the token.
    """
    previous = repo.one(db, t.audit, customer_id=actor, idempotency_key=key)
    fingerprint = digest([target, payload])
    if previous:
        require(previous["request_digest"] == fingerprint, "Idempotency key already used for another request")
        return previous["result"]
    claims = verify("confirmation", token)
    require(isinstance(claims, list) and len(claims) == 5 and claims[:4] == [actor, target, digest(payload), state],
            "Confirmation does not match the request or current resource state")
    approval = repo.one(db, platform.approval, id=claims[4], customer_id=actor, target=target, lock=True)
    now = datetime.now(timezone.utc)
    require(approval is not None and approval["consumed_at"] is None and approval["expires_at"] > now
            and approval["request_digest"] == fingerprint, "Approval is unavailable or already used")
    repo.change(db, platform.approval, {"id": claims[4]}, consumed_at=now)
    return None


def record(
    db: Connection, actor: str, target: str, payload: dict[str, Any],
    key: str | None, result: dict[str, Any],
) -> dict[str, Any]:
    """Store the request fingerprint and result in the audit table.

    Args:
        db: Connection in the same transaction as the retail change.
        actor: Authenticated customer ID.
        target: Order or customer ID.
        payload: JSON-compatible action fields containing an action name.
        key: Customer-scoped idempotency key, required for a successful insert.
        result: JSON-compatible response to return on replay.

    Returns:
        The supplied result.

    Raises:
        IntegrityError: If the audit insert violates a database constraint.
    """
    db.execute(t.audit.insert().values(
        customer_id=actor, idempotency_key=key, action=payload["action"], target=target,
        request_digest=digest([target, payload]), result=result,
    ))
    return result


def address_action(
    db: Connection, actor: str, target: str, address: dict[str, str],
    token: str | None = None, key: str | None = None,
) -> dict[str, Any]:
    """Preview or apply a customer's default address change.

    Preview stores an approval bound to the current address. Confirmation locks
    the customer row, consumes the approval, and updates the customer profile
    and any matching address record in the same transaction as the audit.

    Args:
        db: Connection in the request transaction.
        actor: Authenticated customer ID.
        target: Customer ID, which must match actor.
        address: Validated address fields.
        token: Confirmation token, or None to preview.
        key: Customer-scoped idempotency key for a confirmed write.

    Returns:
        Preview details and token, or the updated customer data.

    Raises:
        HTTPException: If the customer is unavailable (404), confirmation
            fails (409), or signing credentials are unavailable (503).
        SQLAlchemyError: If the database read or write fails.
    """
    row = owned_customer(db, actor, target, lock=token is not None)
    payload = {"action": "default_address", "address": address}
    state = digest(row["address"])
    if token is None:
        return preview(db, actor, target, payload, state)
    previous = authorize_write(db, actor, target, payload, token, key, state)
    if previous is not None:
        return previous
    repo.change(db, t.customer, {"id": target}, address=address)
    repo.change(db, platform.customer_address, {"customer_id": target}, address=address)
    result = {k: v for k, v in row.items() if k != "source_order_ids"}
    return record(db, actor, target, payload, key, {**result, "address": address})


def gift_delta(db: Connection, method: RowMapping | None, delta: Decimal, apply: bool) -> None:
    """Check or change a simulated gift-card balance.

    Args:
        db: Connection in the action transaction.
        method: Customer payment-method row, or None if missing.
        delta: Signed balance change. Negative values debit the card.
        apply: Whether to write the rounded balance after validation.

    Raises:
        HTTPException: If the payment method is missing or the resulting
            gift-card balance is negative (409).

    Note:
        Existing methods of other kinds require no balance check.
    """
    require(method is not None, "Unknown payment method")
    method = cast(RowMapping, method)
    if method["kind"] != "gift_card":
        return
    details = dict(method["details"])
    balance = Decimal(str(details["balance"])) + delta
    require(balance >= 0, "Insufficient gift card balance")
    if apply:
        details["balance"] = str(round(balance, 2))
        repo.change(db, t.payment_method, {"id": method["id"], "customer_id": method["customer_id"]}, details=details)


def order_action(
    db: Connection, actor: str, target: str, payload: dict[str, Any],
    token: str | None = None, key: str | None = None,
) -> dict[str, Any]:
    """Preview or apply a retail action to an owned order.

    Returns and exchanges require delivered orders. Cancellation, shipping
    changes, payment changes, and item modifications require pending orders.
    Item selections respect ordered quantities. Replacements must be different
    available variants of the same product.

    Confirmation locks the customer and order, then records changes and the
    audit result in the caller's transaction. Payments and refunds affect
    only the local simulation. Return and exchange requests create dedicated request records
    without appending payment transactions.

    Args:
        db: Connection in the request transaction.
        actor: Authenticated customer ID.
        target: Order ID.
        payload: Validated action fields, including the action discriminator.
        token: Confirmation token, or None to preview.
        key: Customer-scoped idempotency key for a confirmed write.

    Returns:
        Preview details and token, or the resulting order data.

    Raises:
        HTTPException: If the order or customer is unavailable (404), the
            confirmation or action is ineligible (409), or signing credentials
            are unavailable (503).
        SQLAlchemyError: If the database read or write fails.
    """
    apply = token is not None
    if apply:
        owned_customer(db, actor, actor, lock=True)
    row = owned_order(db, actor, target, lock=apply)
    history: list[RowMapping | dict[str, Any]] = list(repo.many(db, t.payment_transaction, order_id=target))
    items = repo.many(db, t.order_item, order_id=target)
    state = digest([
        row["status"], row["address"], row["action_details"],
        [(r["kind"], r["payment_method_id"], str(r["amount"])) for r in history],
        [(r["item_id"], str(r["price"])) for r in items],
    ])
    if apply:
        previous = authorize_write(db, actor, target, payload, token, key, state)
        if previous is not None:
            return previous

    action = payload["action"]
    status = row["status"]
    require(status == ("delivered" if action in ("return", "exchange") else "pending"), "Order status is ineligible")
    updates = {}
    summary = {}

    def method(key: str) -> RowMapping | None:
        """Find the acting customer's payment method by ID, if it exists."""
        return repo.one(db, t.payment_method, customer_id=actor, id=key)

    def transaction(kind: str, amount: Decimal, method_id: str) -> None:
        """Append a simulated payment or refund only for a confirmed action."""
        if apply:
            repo.append_transaction(db, target, history, kind, amount, method_id)

    if action == "cancel":
        outstanding = defaultdict(Decimal)
        for payment in history:
            amount = payment["amount"]
            outstanding[payment["payment_method_id"]] += amount if payment["kind"] == "payment" else -amount
        require(bool(outstanding) and all(amount >= 0 for amount in outstanding.values()), "Unbalanced payment history")
        summary["refunds"] = []
        for method_id, amount in outstanding.items():
            if amount:
                gift_delta(db, method(method_id), amount, apply)
                transaction("refund", amount, method_id)
                summary["refunds"].append({"payment_method_id": method_id, "amount": str(amount)})
        updates = {"status": "cancelled", "action_details": {"cancel_reason": payload["reason"]}}
    elif action == "shipping_address":
        updates["address"] = payload["address"]
    else:
        method_id = payload["payment_method_id"]
        selected = method(method_id)
        require(selected is not None, "Unknown payment method")
        selected = cast(RowMapping, selected)
        if action == "payment":
            require(len(history) == 1 and history[0]["kind"] == "payment", "Expected exactly one original payment")
            original = history[0]
            old_id, amount = original["payment_method_id"], original["amount"]
            require(method_id != old_id, "Choose a different payment method")
            gift_delta(db, selected, -amount, apply)
            gift_delta(db, method(old_id), amount, apply)
            transaction("payment", amount, method_id)
            transaction("refund", amount, old_id)
            summary["amount"] = str(amount)
        else:
            available = defaultdict(deque)
            for item in items:
                available[item["item_id"]].append(item)
            chosen = []
            for item_id in payload["item_ids"]:
                require(bool(available[item_id]), "Requested item quantity exceeds order quantity")
                chosen.append(available[item_id].popleft())
            if action == "return":
                require(selected["kind"] == "gift_card" or bool(history and history[0]["payment_method_id"] == method_id),
                        "Refund requires the original payment method or an existing gift card")
                updates = {"status": "return requested", "action_details": {
                    "return_items": sorted(payload["item_ids"]), "return_payment_method_id": method_id,
                }}
            else:
                require(len(chosen) == len(payload["new_item_ids"]), "Provide one replacement per requested item")
                difference = Decimal(0)
                for item, replacement in zip(chosen, payload["new_item_ids"]):
                    variant = repo.one(db, t.variant, id=replacement, product_id=item["product_id"])
                    require(variant and variant["available"] and replacement != item["item_id"],
                            "Replacement must be a different available variant of the same product")
                    variant = cast(RowMapping, variant)
                    difference += variant["price"] - item["price"]
                    if apply and action == "modify_items":
                        repo.change(db, t.order_item, {"order_id": target, "position": item["position"]},
                                    item_id=replacement, price=variant["price"], options=variant["options"])
                difference = round(difference, 2)
                summary["price_difference"] = str(difference)
                gift_delta(db, selected, -difference, apply and action == "modify_items")
                if action == "modify_items":
                    transaction("payment" if difference > 0 else "refund", abs(difference), method_id)
                    updates["status"] = "pending (item modified)"
                else:
                    updates = {"status": "exchange requested", "action_details": {
                        "exchange_items": sorted(payload["item_ids"]), "exchange_new_items": sorted(payload["new_item_ids"]),
                        "exchange_payment_method_id": method_id, "exchange_price_difference": str(difference),
                    }}
    if not apply:
        return preview(db, actor, target, payload, state, status_after=updates.get("status", status), **summary)
    if action in ("return", "exchange"):
        request_table = platform.return_request if action == "return" else platform.exchange_request
        platform_repo.create(db, request_table, order_id=target, details=updates["action_details"])
    if updates:
        repo.change(db, t.order, {"id": target}, **updates)
    return record(db, actor, target, payload, key, {**row, **updates})
