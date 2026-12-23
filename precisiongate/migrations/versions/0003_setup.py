"""Hospital setup: first passwords, dated activity, kinds of unit, licence renewals."""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("must_change", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("kpis", sa.Column("automatic", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("update kpis set automatic = (enterer_id is null)")
    op.add_column("weight_sets", sa.Column("unit_type", sa.String(30), nullable=True))
    op.execute("update weight_sets set unit_type = (select min(u.unit_type) from units u where u.template = weight_sets.template "
               "and u.tenant_id = weight_sets.tenant_id) where template is not null")
    op.create_table(
        "unit_activity",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("unit_id", sa.Integer(), nullable=False),
        sa.Column("activity", sa.Float(), nullable=False),
        sa.Column("effective_cycle", sa.String(7), nullable=False),
        sa.Column("change_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], name=op.f("fk_unit_activity_unit_id")),
        sa.ForeignKeyConstraint(["change_id"], ["change_requests.id"], name=op.f("fk_unit_activity_change_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_unit_activity")))
    op.create_index(op.f("ix_unit_activity_unit_id"), "unit_activity", ["unit_id"])
    op.add_column("licences", sa.Column("reference", sa.String(200), nullable=False, server_default=""))
    op.add_column("licences", sa.Column("replaces_id", sa.Integer(), nullable=True))
    op.add_column("licences", sa.Column("recorded_at", sa.DateTime(), nullable=True))
    op.add_column("licences", sa.Column("change_id", sa.Integer(), nullable=True))
    op.create_foreign_key(op.f("fk_licences_replaces_id"), "licences", "licences", ["replaces_id"], ["id"])
    op.create_foreign_key(op.f("fk_licences_change_id"), "licences", "change_requests", ["change_id"], ["id"])


def downgrade() -> None:
    for c in ("change_id", "recorded_at", "replaces_id", "reference"):
        op.drop_column("licences", c)
    op.drop_table("unit_activity")
    op.drop_column("weight_sets", "unit_type")
    op.drop_column("kpis", "automatic")
    op.drop_column("users", "must_change")
