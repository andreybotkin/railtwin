"""Alembic environment for the RailTwin database.

``target_metadata`` is the shared ORM metadata from ``railtwin_core.db`` so that
``alembic check`` can detect drift between the models and the migration history
(CI runs it against a freshly migrated PostGIS database). PostGIS-specific
objects are filtered with GeoAlchemy2's Alembic helpers.
"""

import asyncio
from logging.config import fileConfig
from typing import TYPE_CHECKING

from alembic import context
from geoalchemy2 import alembic_helpers
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.config import get_settings
from railtwin_core.db import Base

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection

config = context.config
# ``python -m app`` passes the URL explicitly; the bare ``alembic`` CLI falls
# back to the service settings (DATABASE_URL).
database_url = config.get_main_option("sqlalchemy.url") or get_settings().database_url
config.set_main_option("sqlalchemy.url", database_url)

# The ``alembic`` CLI configures logging from alembic.ini; ``python -m app``
# already did (structlog) and opts out, so its JSON logs stay intact.
if config.config_file_name is not None and config.attributes.get(
    "configure_logger", True
):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _include_object(obj, name, type_, reflected, compare_to):  # type: ignore[no-untyped-def]
    # Ignore tables we do not model: PostGIS extension tables (spatial_ref_sys,
    # tiger/topology schemas) and Alembic's own bookkeeping table.
    if type_ == "table" and reflected and name not in target_metadata.tables:
        return False
    return alembic_helpers.include_object(obj, name, type_, reflected, compare_to)


def _configure(**kwargs: object) -> None:
    context.configure(
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=False,
        include_object=_include_object,
        include_schemas=False,
        process_revision_directives=alembic_helpers.writer,
        render_item=alembic_helpers.render_item,
        **kwargs,
    )


def run_migrations_offline() -> None:
    _configure(
        url=config.get_main_option("sqlalchemy.url"),
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = database_url
    connectable = async_engine_from_config(
        configuration, prefix="sqlalchemy.", poolclass=pool.NullPool
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
