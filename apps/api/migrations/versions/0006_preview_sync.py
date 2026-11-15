"""Durable coordination of preview jobs, retirement and secret retention."""
from alembic import op

revision = "0006_preview_sync"
down_revision = "0005_deployment_retry"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE preview_sync_jobs (
            project_id uuid PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
            generation bigint NOT NULL DEFAULT 1,
            next_attempt_at timestamptz NOT NULL DEFAULT now(),
            lease_token uuid, lease_until timestamptz,
            attempts integer NOT NULL DEFAULT 0
        )
    """)


def downgrade():
    op.drop_table("preview_sync_jobs")
