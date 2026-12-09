"""Read and update retail tables using caller-managed transactions."""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import Table, select, update
from sqlalchemy.engine import Connection, RowMapping

from backend.app.models import tables as t


def one(db: Connection, table: Table, lock: bool = False, **where: Any) -> RowMapping | None:
    """Fetch a single row by column equality.

    Args:
        db: Active connection.
        table: Table to query.
        lock: Whether to lock the match until transaction end.
        **where: Column names and values to match.

    Returns:
        The matching row, or None if no row matches.

    Raises:
        MultipleResultsFound: If more than one row matches.
    """
    query = select(table).filter_by(**where)
    return db.execute(query.with_for_update() if lock else query).mappings().one_or_none()


def many(
    db: Connection, table: Table, offset: int = 0, limit: int | None = None, **where: Any,
) -> Sequence[RowMapping]:
    """Fetch a page of matching rows in primary-key order.

    Args:
        db: Active connection.
        table: Table to query.
        offset: Number of matching rows to skip.
        limit: Maximum rows to fetch, or None for no limit.
        **where: Column names and values to match.

    Returns:
        The matching page, which may be empty.
    """
    query = select(table).filter_by(**where).order_by(*table.primary_key).offset(offset).limit(limit)
    return db.execute(query).mappings().all()


def change(db: Connection, table: Table, where: Mapping[str, Any], **values: Any) -> None:
    """Update matching rows in the caller's transaction.

    Args:
        db: Active connection.
        table: Table to update.
        where: Equality filters. An empty mapping matches every row.
        **values: Column names and their replacement values.
    """
    db.execute(update(table).filter_by(**where).values(**values))


def append_transaction(
    db: Connection, order_id: str, history: list[RowMapping | dict[str, Any]],
    kind: str, amount: Decimal, method_id: str,
) -> None:
    """Insert and append a simulated payment-history entry.

    Args:
        db: Connection in the order action transaction.
        order_id: Order receiving the transaction.
        history: Current history in position order. Its length sets the new
        position, and the new entry is appended after insertion.
        kind: Either payment or refund.
        amount: Nonnegative transaction amount.
        method_id: Existing payment method ID.

    Raises:
        IntegrityError: If the insert violates a database constraint.
    """
    row = dict(order_id=order_id, position=len(history), kind=kind, amount=amount, payment_method_id=method_id)
    db.execute(t.payment_transaction.insert().values(**row))
    history.append(row)

def search_catalog(db: Connection, query: str, offset: int, limit: int) -> list[RowMapping]:
    """Search the external catalog using PostgreSQL full-text search.

    Args:
        db: Connection in the caller's transaction.
        query: Text interpreted with web-search syntax and the simple dictionary.
        offset: Number of matching rows to skip.
        limit: Maximum number of rows to return.

    Returns:
        Rows ordered by descending relevance, then by product ID.
    """
    from sqlalchemy import func, literal_column

    document = t.catalog.c.search_vector
    keywords = func.websearch_to_tsquery(literal_column("'simple'::regconfig"), query)
    statement = (
        select(t.catalog).where(document.op("@@")(keywords))
        .order_by(func.ts_rank(document, keywords).desc(), t.catalog.c.id)
        .offset(offset).limit(limit)
    )
    return list(db.execute(statement).mappings())
