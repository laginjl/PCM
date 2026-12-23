"""PostgreSQL shows and accepts only the rows of one organisation, whatever the program asks for.

The program names the organisation at the start of each transaction (db.scope). A table without
tenant_id is reached through the row it belongs to. Before anyone has signed in there is no
organisation yet: then only people, sessions and organisation names can be read, which sign in needs.
The rule does not bind the owner of the tables, so that migrations see every row. The program must
therefore connect as a user of its own (deploy/app_role.sql), and refuses to start otherwise.
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

HERE = "nullif(current_setting('pg.tenant', true), '')::int"
OWN = ("attention_policies", "audit_events", "care_actions", "change_requests", "critical_events", "critical_requirements", "evidence", "frames", "gi_items",
       "imports", "judgements", "kpis", "licences", "metric_specs", "observations", "standards", "units", "weight_sets")
THROUGH = {"adjustments": ("unit_id", "units"), "unit_activity": ("unit_id", "units"), "role_assignments": ("unit_id", "units"), "indicators": ("spec_id", "metric_specs"),
           "scores": ("judgement_id", "judgements"), "constructs": ("evidence_id", "evidence"), "data_elements": ("evidence_id", "evidence"),
           "validations": ("evidence_id", "evidence"), "not_applicable": ("kpi_id", "kpis"), "evaluations": ("kpi_id", "kpis"),
           "care_steps": ("care_id", "care_actions"), "performance_states": ("evaluation_id", "evaluations")}
OPEN_BEFORE_SIGN_IN = {"users": "tenant_id", "tenants": "id"}


def rules() -> dict[str, str]:
    out = {t: f"tenant_id = {HERE}" for t in OWN}
    out |= {t: f"{column} in (select id from {parent})" for t, (column, parent) in THROUGH.items()}
    return out | {t: f"{HERE} is null or {column} = {HERE}" for t, column in OPEN_BEFORE_SIGN_IN.items()}


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for t, rule in rules().items():
        op.execute(f"alter table {t} enable row level security")
        op.execute(f"create policy one_organisation on {t} using ({rule})")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for t in rules():
        op.execute(f"drop policy one_organisation on {t}")
        op.execute(f"alter table {t} disable row level security")
