from os import getenv

from alembic import context
from sqlalchemy import create_engine, pool

from backend.app.operations.db import Base

database_url = getenv("AGROVISION_DATABASE_URL")
if not database_url:
    raise RuntimeError("Set AGROVISION_DATABASE_URL before running migrations")

if context.is_offline_mode():
    context.configure(url=database_url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
