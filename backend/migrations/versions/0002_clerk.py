"""Replace local credentials with Clerk identities."""

import sqlalchemy as sa
from alembic import op

revision = "0002_clerk"
down_revision = "0001_operations"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("clerk_user_id", sa.String(128)))
    op.add_column("users", sa.Column("clerk_updated_at", sa.BigInteger()))
    op.add_column(
        "users", sa.Column("clerk_deleted", sa.Boolean(), server_default=sa.false(), nullable=False)
    )
    op.create_unique_constraint("users_clerk_user_id_key", "users", ["clerk_user_id"])
    op.drop_constraint("users_email_key", "users", type_="unique")
    op.alter_column("users", "email", nullable=True)
    op.execute("UPDATE users SET active = false")
    op.execute(
        "UPDATE workflow_jobs SET dedupe_key = 'sandbox_assignment:' || "
        "(SELECT farmer_id FROM incidents WHERE incidents.id = workflow_jobs.incident_id) "
        "WHERE dedupe_key = 'sandbox_assignment'"
    )
    op.drop_table("login_sessions")
    op.drop_column("users", "password")


def downgrade():
    raise RuntimeError("Restore a pre-Clerk database backup to recover local accounts")
