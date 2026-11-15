"""Track platform submissions to the private build service."""

from alembic import op

revision = "0003_project_build_jobs"
down_revision = "0002_project_editor"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE deployments ADD COLUMN build_request jsonb,
            ADD COLUMN build_job_id text UNIQUE, ADD COLUMN build_state text
    """)
    op.execute("""
        CREATE UNIQUE INDEX deployments_one_pending_build ON deployments (project_id)
        WHERE build_state IN ('SUBMITTING', 'QUEUED', 'VALIDATING', 'BUILDING')
    """)


def downgrade():
    op.drop_index("deployments_one_pending_build", table_name="deployments")
    op.drop_column("deployments", "build_state")
    op.drop_column("deployments", "build_job_id")
    op.drop_column("deployments", "build_request")
