from alembic import context

from app.database import make_engine
from app.models import Base

if context.is_offline_mode():
    raise RuntimeError("CloudVault migrations require a live SQLite connection")

engine = make_engine(context.config.attributes.get("db_path"))
try:
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            transactional_ddl=True,
        )
        with context.begin_transaction():
            context.run_migrations()
finally:
    engine.dispose()
