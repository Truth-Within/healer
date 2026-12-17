from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import get_settings
from app.models import metadata

config = context.config


def include_object(obj, name, type_, reflected, compare_to):
    # PostGIS/tiger system tables are not ours.
    if type_ == "table" and reflected and compare_to is None:
        return False
    return True


def run_migrations_online() -> None:
    url = config.attributes.get("database_url") or get_settings().database_url
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata, include_object=include_object,
                          compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
