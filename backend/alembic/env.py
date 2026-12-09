"""Run Alembic against the retail and platform metadata using an offline URL or a live connection."""

from alembic import context

from backend.app.db.session import connect, database_url
from backend.app.models import platform as _platform  # noqa: F401 - register platform tables
from backend.app.models.tables import metadata

if context.is_offline_mode():
    context.configure(url=database_url(), target_metadata=metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with connect().connect() as connection:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()
