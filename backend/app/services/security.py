"""Authenticate scoped tokens and fingerprint retail request data."""

import hashlib
import hmac
import json
import os
import time
from base64 import urlsafe_b64decode, urlsafe_b64encode
from typing import Any

from fastapi import HTTPException


def secret() -> bytes:
    """Load the signing key from AUTH_SECRET.

    Returns:
        The encoded signing key.

    Raises:
        HTTPException: If the configured key is shorter than 32 bytes (503).
    """
    key = os.getenv("AUTH_SECRET", "").encode()
    if len(key) < 32:
        raise HTTPException(503, "Signing credentials unavailable")
    return key


def sign(scope: str, payload: object, ttl: int) -> str:
    """Sign a scoped payload with an expiration time.

    Args:
        scope: Token purpose, such as customer or confirmation.
        payload: JSON-serializable data to embed in the token.
        ttl: Lifetime in seconds from issuance.

    Returns:
        A URL-safe base64 message followed by its hexadecimal HMAC.

    Raises:
        HTTPException: If signing credentials are unavailable (503).
        TypeError: If the payload is not JSON-serializable.
        ValueError: If the payload contains circular references.

    Note:
        The token holder can read the signed payload.
    """
    data = urlsafe_b64encode(json.dumps([scope, int(time.time()) + ttl, payload], separators=(",", ":")).encode())
    return f"{data.decode()}.{hmac.digest(secret(), data, 'sha256').hex()}"


def verify(scope: str, token: str) -> Any:
    """Check a token's signature, scope, and expiration.

    Args:
        scope: Purpose the encoded token must match.
        token: Token produced by sign.

    Returns:
        The decoded JSON payload.

    Raises:
        HTTPException: If the token is invalid or expired (401 for customer
            tokens, 409 for other scopes), or the signing key is unavailable (503).
    """
    try:
        encoded, signature = token.split(".", 1)
        if not hmac.compare_digest(signature, hmac.digest(secret(), encoded.encode(), "sha256").hex()):
            raise ValueError
        actual_scope, expires, payload = json.loads(urlsafe_b64decode(encoded))
        if actual_scope != scope or expires <= time.time():
            raise ValueError
        return payload
    except (TypeError, ValueError):
        raise HTTPException(401 if scope == "customer" else 409, "Invalid or expired token") from None


def digest(payload: object) -> str:
    """Fingerprint compact JSON with sorted keys.

    Args:
        payload: JSON-serializable data with sortable dictionary keys.

    Returns:
        The hexadecimal SHA-256 digest.

    Raises:
        TypeError: If the payload cannot be serialized or its keys cannot be sorted.
        ValueError: If the payload contains circular references.
    """
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
