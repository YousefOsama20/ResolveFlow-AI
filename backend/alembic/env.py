"""Run Alembic against the retail and platform metadata using an offline URL or a live connection."""

from alembic import context
from sqlalchemy import text

from backend.app.db.session import connect, database_url
from backend.app.models import knowledge as _knowledge  # noqa: F401 - register evidence metadata
from backend.app.models import platform as _platform  # noqa: F401 - register platform tables
from backend.app.models.tables import metadata


def include_name(name: str | None, object_type: str, parent_names: dict[str, str | None]) -> bool:
    """Exclude Alembic's own version table from schema comparisons."""
    return object_type != "table" or name != "alembic_version"


if context.is_offline_mode():
    context.configure(url=database_url(), target_metadata=metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with connect().connect() as connection:
        # Set the version table explicitly so a test schema can resolve vector
        # operators in public without reusing the production revision table.
        namespace = connection.scalar(text("SELECT current_schema()"))
        connection.commit()
        context.configure(connection=connection, target_metadata=metadata, version_table_schema=namespace,
                          include_name=include_name)
        with context.begin_transaction():
            context.run_migrations()
