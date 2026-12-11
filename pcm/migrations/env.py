"""Alembic environment for PrecisionGate.

The database comes from, in order: a connection handed over by pcm.db.migrate()
(the seeds, tests and in-memory databases use this), or PCM_DATABASE_URL via
pcm.db (the alembic command line).
"""
from logging.config import fileConfig

from alembic import context

from pcm import db as dbm
from pcm.models import Base

config = context.config
target_metadata = Base.metadata

# Configure logging only when run from the command line; never reset the app's or pytest's loggers.
if config.config_file_name is not None and "connection" not in config.attributes:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

OPTIONS = dict(
    target_metadata=target_metadata,
    render_as_batch=True,  # SQLite can only change a column by copying the table; batch mode does that
    compare_type=True,
)


def run_offline() -> None:
    """Write the SQL to stdout instead of running it (alembic upgrade head --sql)."""
    context.configure(url=dbm.DATABASE_URL, literal_binds=True, dialect_opts={"paramstyle": "named"}, **OPTIONS)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        context.configure(connection=connection, **OPTIONS)
        with context.begin_transaction():
            context.run_migrations()
        return
    with dbm.engine().connect() as conn:
        context.configure(connection=conn, **OPTIONS)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
