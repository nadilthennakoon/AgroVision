"""Retire the test email workflow while preserving historical delivery records."""

import sqlalchemy as sa
from alembic import op

revision = "0003_assignment_email"
down_revision = "0002_clerk"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users", sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column("workflow_jobs", sa.Column("provider_message_id", sa.String(128)))
    op.execute(
        "UPDATE workflow_jobs SET kind = 'legacy_email', "
        "status = CASE WHEN status = 'pending' THEN 'failed' "
        "WHEN status = 'running' THEN 'uncertain' ELSE status END, "
        "last_error = CASE WHEN status IN ('pending','running') THEN 'transport_retired' "
        "ELSE last_error END, lease_token = NULL, lease_until = NULL "
        "WHERE kind = 'sandbox_email'"
    )
    op.drop_column("workflow_jobs", "dedupe_key")
    op.drop_column("incidents", "sandbox_demo")


def downgrade():
    raise RuntimeError("Restore a pre-migration backup to recover the retired workflow")
