"""Refresh published files so existing portfolios expose project types.

The public page now uses the project type to render live demos below the CV.
Published snapshots already contain this field, so existing sites only need a
static re-projection; owners do not need to publish again.
"""
from alembic import op

revision = "0009_refresh_published_types"
down_revision = "0008_owner_activity"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        INSERT INTO publish_jobs (portfolio_id, action, state)
        SELECT id, 'sync', 'PENDING'
        FROM portfolios
        WHERE is_published AND active_slot IN (1, 2)
        ON CONFLICT (portfolio_id, action)
        WHERE state IN ('PENDING', 'BUILDING', 'PUBLISHING')
        DO UPDATE SET updated_at = clock_timestamp(), next_attempt_at = now()
    """)


def downgrade():
    # A completed static-site refresh cannot be undone by a schema rollback.
    pass
