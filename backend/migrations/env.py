"""Runs as app_owner, a role that is not a superuser. The API and worker never use this connection."""

import os

from alembic import context
from sqlalchemy import create_engine, text

url = context.config.attributes.get("url") or os.environ["COLOPHON_MIGRATION_URL"]
engine = create_engine(url)
with engine.connect() as connection:
    # One migration run at a time, even if several containers start together.
    connection.execute(text("SELECT pg_advisory_lock(724001)"))
    connection.commit()
    context.configure(connection=connection, version_table_schema="migrations", transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
