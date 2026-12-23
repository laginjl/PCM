"""Files of figures, time taken to enter a figure, and the second step at sign in."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("second_key", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("second_step", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("second_last", sa.Integer(), nullable=True))
    op.add_column("users", sa.Column("recovery", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=True))
    op.add_column("login_sessions", sa.Column("halfway", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "imports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("file_name", sa.String(160), nullable=False),
        sa.Column("file_hash", sa.String(64), nullable=False),
        sa.Column("read_at", sa.DateTime(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("rows", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name=op.f("fk_imports_tenant_id")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_imports_user_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports")))
    op.create_index(op.f("ix_imports_tenant_id"), "imports", ["tenant_id"])
    op.create_index(op.f("ix_imports_user_id"), "imports", ["user_id"])
    op.add_column("evidence", sa.Column("seconds", sa.Integer(), nullable=True))
    op.add_column("evidence", sa.Column("import_id", sa.Integer(), nullable=True))
    op.create_foreign_key(op.f("fk_evidence_import_id"), "evidence", "imports", ["import_id"], ["id"])


def downgrade() -> None:
    op.drop_column("evidence", "import_id")
    op.drop_column("evidence", "seconds")
    op.drop_table("imports")
    op.drop_column("login_sessions", "halfway")
    for c in ("recovery", "second_last", "second_step", "second_key"):
        op.drop_column("users", c)
