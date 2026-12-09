"""Write and query platform rows within a caller-owned transaction."""

from typing import Any
from uuid import uuid4

from sqlalchemy import Table, insert, select
from sqlalchemy.engine import Connection, RowMapping
from sqlalchemy.orm import Session

from backend.app.models.platform import UserAccount


def create(db: Connection, table: Table, **values: Any) -> RowMapping:
    """Insert one row and read it back with PostgreSQL RETURNING.

    Args:
        db: Connection in the caller's transaction.
        table: Target table.
        **values: Column values for the insert.

    Returns:
        The inserted row, including database defaults.

    Raises:
        IntegrityError: If the insert violates a database constraint.
    """
    return db.execute(insert(table).values(**values).returning(table)).mappings().one()


def create_resource(db: Connection, table: Table, **values: Any) -> RowMapping:
    """Insert a platform resource with a generated UUID hex ID.

    Args:
        db: Connection in the caller's transaction.
        table: Target table with an application-assigned id column.
        **values: Non-ID column values for the insert.

    Returns:
        The inserted resource row.

    Raises:
        IntegrityError: If the insert violates a database constraint.
    """
    return create(db, table, id=uuid4().hex, **values)


def page(
    db: Connection, table: Table, organization_id: str, offset: int, limit: int, **filters: Any,
) -> list[RowMapping]:
    """Query a page of resources within one organization.

    Args:
        db: Connection in the caller's transaction.
        table: Tenant table with organization_id, created_at, and id columns.
        organization_id: ID of the organization to query.
        offset: Number of matches to skip.
        limit: Maximum number of rows.
        **filters: Additional column equality filters.

    Returns:
        Matching rows ordered by creation time and then ID.
    """
    statement = (
        select(table).filter_by(organization_id=organization_id, **filters)
        .order_by(table.c.created_at, table.c.id).offset(offset).limit(limit)
    )
    return list(db.execute(statement).mappings())


def account_credentials(db: Connection, email: str) -> tuple[str, str] | None:
    """Look up login credentials using an ORM session bound to the connection.

    Args:
        db: Connection in the caller's transaction.
        email: Case-folded account email.

    Returns:
        The account ID and password hash, or None if no account matches.
    """
    with Session(bind=db) as session:
        account = session.scalar(select(UserAccount).filter_by(email=email))
        return (account.id, account.password_hash) if account is not None else None
