"""PostgreSQL refuses to change or delete rows of the record, whoever asks through SQL.

The table owner can still drop the trigger. That is why the audit chain is also sealed with a key kept
outside the database.
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = ("audit_events", "evidence", "data_elements", "constructs", "validations", "evaluations", "performance_states", "scores", "care_steps")


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("""create function pg_append_only() returns trigger language plpgsql as $$
        begin raise exception 'rows in % are never changed or deleted', tg_table_name; end $$""")
    for t in TABLES:
        op.execute(f"create trigger append_only before update or delete on {t} for each row execute function pg_append_only()")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for t in TABLES:
        op.execute(f"drop trigger append_only on {t}")
    op.execute("drop function pg_append_only()")
