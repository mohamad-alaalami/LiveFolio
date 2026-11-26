"""Record privacy-minimal public views and accepted preview launch requests."""
from alembic import op

revision = "0008_owner_activity"
down_revision = "0007_publish_pipeline"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE portfolio_page_views (
            id uuid PRIMARY KEY,
            portfolio_id uuid NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
            day date NOT NULL DEFAULT (now() AT TIME ZONE 'UTC')::date,
            viewed_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX portfolio_page_views_owner_time_idx ON portfolio_page_views (portfolio_id, viewed_at DESC)")
    op.execute("""
        CREATE TABLE project_preview_launches (
            request_id uuid NOT NULL,
            project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            portfolio_id uuid NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
            launched_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (project_id, request_id)
        )
    """)
    op.execute("CREATE INDEX project_preview_launches_owner_time_idx ON project_preview_launches (portfolio_id, launched_at DESC)")


def downgrade():
    op.drop_table("project_preview_launches")
    op.drop_table("portfolio_page_views")
