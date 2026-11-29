"""Owner-reviewed AI demo drafts and UTC daily usage."""
from alembic import op

revision = "0014_demo_videos"
down_revision = "0013_chatbot"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE demo_video_jobs (
        id uuid PRIMARY KEY,
        portfolio_id uuid NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
        project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        kind text NOT NULL CHECK (kind IN ('plan', 'film')),
        state text NOT NULL,
        language text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        produced boolean NOT NULL DEFAULT false,
        plan jsonb,
        preview_job_id text,
        fingerprint text NOT NULL
    )""")
    op.execute("CREATE INDEX demo_video_jobs_project_day ON demo_video_jobs(project_id, created_at DESC)")
    op.execute("CREATE INDEX demo_video_jobs_portfolio_day ON demo_video_jobs(portfolio_id, created_at DESC)")


def downgrade():
    op.execute("DROP TABLE demo_video_jobs")
