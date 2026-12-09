"""Authenticate platform accounts and enforce organization permissions."""

import os
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import HTTPException
from sqlalchemy import delete
from sqlalchemy.engine import Connection, RowMapping
from sqlalchemy.exc import IntegrityError

from backend.app.models import platform as t
from backend.app.repositories import platform as repo
from backend.app.repositories import retail as rows

ISSUER = "resolveflow"
AUDIENCE = "resolveflow-api"
WRITERS = frozenset({"owner", "admin", "agent"})
ADMINS = frozenset({"owner", "admin"})
passwords = PasswordHasher()
dummy_hash = passwords.hash(uuid4().hex)


@dataclass(frozen=True)
class Actor:
    """Identify a platform user and their current organization membership."""

    user_id: str
    organization_id: str
    role: str


def signing_key() -> str:
    """Load the platform JWT signing key.

    Raises:
        HTTPException: If JWT_SECRET encodes to fewer than 32 bytes (503).
    """
    key = os.getenv("JWT_SECRET", "")
    if len(key.encode()) < 32:
        raise HTTPException(503, "JWT signing credentials unavailable")
    return key


def decode(token: str, expected: str) -> dict[str, Any]:
    """Validate a platform JWT and check its token kind.

    Args:
        token: Encoded platform JWT.
        expected: Required token kind, access or refresh.

    Returns:
        Validated claims with string subject, session, and token IDs.

    Raises:
        HTTPException: If validation fails (401) or the signing key is unavailable (503).
    """
    try:
        claims = jwt.decode(token, signing_key(), algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE,
                            options={"require": ["exp", "iat", "sub", "jti", "sid", "kind"]})
        if claims["kind"] == expected and all(isinstance(claims[k], str) for k in ("sub", "sid", "jti")):
            return claims
    except jwt.InvalidTokenError:
        pass
    raise HTTPException(401, "Invalid or expired session token")


def token_pair(user_id: str, session_id: str, refresh_id: str, expires: datetime) -> dict[str, str]:
    """Issue access and refresh tokens for a session.

    Access expires after at most 15 minutes. Refresh expires with the session.

    Args:
        user_id: Account ID used as the subject.
        session_id: ID of the persisted session.
        refresh_id: Current refresh token identifier.
        expires: Session expiration timestamp in UTC.

    Returns:
        Both JWTs and the bearer token type.

    Raises:
        HTTPException: If JWT signing credentials are unavailable (503).
    """
    now = datetime.now(timezone.utc)
    base = {"sub": user_id, "iss": ISSUER, "aud": AUDIENCE, "iat": now, "sid": session_id}
    access = jwt.encode({**base, "exp": min(now + timedelta(minutes=15), expires), "kind": "access",
                         "jti": uuid4().hex}, signing_key(), algorithm="HS256")
    refresh = jwt.encode({**base, "exp": expires, "kind": "refresh", "jti": refresh_id},
                         signing_key(), algorithm="HS256")
    return {"access_token": access, "refresh_token": refresh, "token_type": "bearer"}


def register(db: Connection, email: str, password: str) -> dict[str, str]:
    """Register an account with an Argon2 password hash.

    Insert the account in a savepoint so a uniqueness conflict can be handled.

    Args:
        db: Connection in the caller's transaction.
        email: Validated email, case-folded before storage.
        password: Plaintext password from the validated registration request.

    Returns:
        The new account's public ID and stored email.

    Raises:
        HTTPException: If the email is already registered (409).
        IntegrityError: If another database integrity constraint fails.
    """
    try:
        with db.begin_nested():
            row = repo.create_resource(db, t.user, email=email.casefold(), password_hash=passwords.hash(password))
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise HTTPException(409, "Email already registered") from None
        raise
    return {"id": row["id"], "email": row["email"]}


def login(db: Connection, email: str, password: str) -> dict[str, str]:
    """Verify credentials and create a seven-day refresh session.

    Verify against a dummy hash when the account is absent. Rehash a valid
    password when the Argon2 settings require it.

    Args:
        db: Connection in the caller's transaction.
        email: Account email, case-folded before lookup.
        password: Password to verify against the stored hash.

    Returns:
        Access and refresh tokens for the newly created session.

    Raises:
        HTTPException: If credentials are invalid (401) or signing is unavailable (503).
    """
    credentials = repo.account_credentials(db, email.casefold())
    try:
        passwords.verify(credentials[1] if credentials else dummy_hash, password)
    except VerificationError:
        raise HTTPException(401, "Invalid credentials") from None
    if credentials is None:
        raise HTTPException(401, "Invalid credentials")
    user_id, password_hash = credentials
    if passwords.check_needs_rehash(password_hash):
        rows.change(db, t.user, {"id": user_id}, password_hash=passwords.hash(password))
    refresh_id = uuid4().hex
    expires = datetime.now(timezone.utc) + timedelta(days=7)
    session = repo.create_resource(db, t.session, user_id=user_id, refresh_id=refresh_id, expires_at=expires)
    return token_pair(user_id, session["id"], refresh_id, expires)


def active_session(db: Connection, claims: Mapping[str, Any], *, lock: bool = False) -> RowMapping:
    """Fetch the live session named by the verified token.

    Args:
        db: Connection in the caller's transaction.
        claims: Validated session claims containing sub and sid.
        lock: Whether to lock the session row until the transaction ends.

    Returns:
        The session row.

    Raises:
        HTTPException: If the session is missing or expired (401).
    """
    session = rows.one(db, t.session, id=claims["sid"], user_id=claims["sub"], lock=lock)
    if session is None or session["expires_at"] <= datetime.now(timezone.utc):
        raise HTTPException(401, "Session has ended")
    return session


def rotate(db: Connection, token: str) -> dict[str, str]:
    """Rotate a refresh token under a database row lock.

    Replace the stored refresh identifier and retain the original session expiry.

    Args:
        db: Connection in the caller's transaction.
        token: Current refresh JWT.

    Returns:
        Replacement access and refresh tokens for the same session.

    Raises:
        HTTPException: If the token is invalid, expired, already rotated, or its
            session has ended (401), or signing is unavailable (503).
    """
    claims = decode(token, "refresh")
    session = active_session(db, claims, lock=True)
    if session["refresh_id"] != claims["jti"]:
        raise HTTPException(401, "Refresh token already rotated")
    refresh_id = uuid4().hex
    rows.change(db, t.session, {"id": session["id"]}, refresh_id=refresh_id)
    return token_pair(claims["sub"], session["id"], refresh_id, session["expires_at"])


def authenticate(db: Connection, authorization: str | None) -> dict[str, Any]:
    """Authenticate an access bearer header against a live platform session.

    Args:
        db: Connection in the caller's transaction.
        authorization: Authorization header with a Bearer prefix and at most
        2048 characters.

    Returns:
        Validated access claims.

    Raises:
        HTTPException: If authentication fails (401) or signing is unavailable (503).
    """
    if not authorization or not authorization.startswith("Bearer ") or len(authorization) > 2048:
        raise HTTPException(401, "Access bearer token required")
    claims = decode(authorization[7:], "access")
    active_session(db, claims)
    return claims


def logout(db: Connection, claims: Mapping[str, Any]) -> None:
    """Delete the current database session so its tokens can no longer authenticate.

    Args:
        db: Connection in the caller's transaction.
        claims: Validated session claims containing sub and sid.
    """
    db.execute(delete(t.session).filter_by(id=claims["sid"], user_id=claims["sub"]))


def membership(db: Connection, claims: Mapping[str, Any], organization_id: str) -> Actor:
    """Resolve the caller's current organization membership.

    Args:
        db: Connection in the caller's transaction.
        claims: Validated session claims containing sub and sid.
        organization_id: ID of the organization to query.

    Returns:
        The caller's user ID, organization ID, and stored role.

    Raises:
        HTTPException: If the caller has no membership in the organization (404).
    """
    row = rows.one(db, t.member, organization_id=organization_id, user_id=claims["sub"])
    if row is None:
        raise HTTPException(404, "Organization not found")
    return Actor(claims["sub"], organization_id, row["role"])


def permit(actor: Actor, roles: AbstractSet[str]) -> None:
    """Enforce an organization role requirement.

    Args:
        actor: Acting user's current organization membership.
        roles: Roles allowed to perform the operation.

    Raises:
        HTTPException: If the current role is absent from roles (403).
    """
    if actor.role not in roles:
        raise HTTPException(403, "Insufficient organization permissions")


def verified_customer(db: Connection, claims: Mapping[str, Any], organization_id: str) -> str:
    """Resolve the account's verified customer identity for an organization.

    Args:
        db: Connection in the caller's transaction.
        claims: Validated session claims containing sub and sid.
        organization_id: ID of the organization to query.

    Returns:
        The linked retail customer ID.

    Raises:
        HTTPException: If the organization has no verified identity for this user (403).
    """
    identity = rows.one(db, t.customer_identity, organization_id=organization_id, user_id=claims["sub"])
    if identity is None:
        raise HTTPException(403, "Verified customer identity required")
    return identity["customer_id"]
