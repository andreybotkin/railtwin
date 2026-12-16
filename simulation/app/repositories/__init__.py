"""Read-only PostgreSQL queries used to build the Redis reference read model.

The schema is owned by ``raildbsetup`` (Alembic) and mapped once in
:mod:`railtwin_core.db.models`; the simulation never writes to PostgreSQL.
"""
