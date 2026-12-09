"""Load database configuration and construct the application's SQLAlchemy engine."""

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

load_dotenv()


def database_url() -> str:
    """Read the SQLAlchemy connection URL from DATABASE_URL.

    Returns:
        The configured URL.

    Raises:
        RuntimeError: If DATABASE_URL is unset or empty.
    """
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("Set DATABASE_URL to a PostgreSQL SQLAlchemy URL")
    return url


def connect() -> Engine:
    """Create a database engine with pool checks and hidden SQL parameters.

    Returns:
        An engine that opens connections on demand.

    Raises:
        RuntimeError: If DATABASE_URL is unset or empty.
        ArgumentError: If SQLAlchemy cannot parse the configured URL.
    """
    return create_engine(database_url(), pool_pre_ping=True, hide_parameters=True)
