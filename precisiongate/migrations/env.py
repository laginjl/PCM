from alembic import context

from precisiongate import db
from precisiongate.models import Base

if context.is_offline_mode():
    context.configure(url=db.url(), target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with db.engine_for(db.url()).connect() as conn:
        context.configure(connection=conn, target_metadata=Base.metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
