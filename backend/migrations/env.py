from alembic import context

from app.core.db import get_engine
from app.models import Base

target_metadata = Base.metadata
# Created and migrated by the LangGraph checkpointer, not by Alembic.
LANGGRAPH_TABLES = {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}


def include_object(obj, name, type_, reflected, compare_to):
    return not (type_ == "table" and name in LANGGRAPH_TABLES) and not (
        type_ == "index" and obj.table.name in LANGGRAPH_TABLES
    )


if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported; run against a database.")

with get_engine().connect() as connection:
    context.configure(
        connection=connection, target_metadata=target_metadata, include_object=include_object, compare_type=True
    )
    with context.begin_transaction():
        context.run_migrations()
