"""Asynchronous publishing: jobs, per-project progress and the live static version."""
from alembic import op

revision = "0007_publish_pipeline"
down_revision = "0006_preview_sync"
branch_labels = None
depends_on = None


def upgrade():
    # One row per publish or static-site synchronization. 'publish' freezes the
    # presentation snapshot at the click, waits for the project builds it needs, flips
    # the published slot and then projects it to S3. 'sync' only reprojects the
    # database state (rollback, unpublish, admin disable or restore).
    op.execute("""
        CREATE TABLE publish_jobs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            portfolio_id uuid NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
            action text NOT NULL CHECK (action IN ('publish', 'sync')),
            state text NOT NULL CHECK (state IN
                ('PENDING', 'BUILDING', 'PUBLISHING', 'SUCCEEDED', 'FAILED', 'SUPERSEDED')),
            snapshot jsonb,
            slot_flipped boolean NOT NULL DEFAULT false,
            previous_slot smallint,
            failure_code text,
            failure_detail text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            finished_at timestamptz,
            next_attempt_at timestamptz NOT NULL DEFAULT now(),
            lease_token uuid,
            lease_until timestamptz,
            attempts integer NOT NULL DEFAULT 0,
            CONSTRAINT publish_needs_snapshot CHECK (action <> 'publish' OR snapshot IS NOT NULL)
        )
    """)
    # At most one unfinished job of each kind per portfolio: a second click while a
    # publish runs returns the running job instead of queueing another.
    op.execute("""
        CREATE UNIQUE INDEX publish_jobs_one_active ON publish_jobs (portfolio_id, action)
        WHERE state IN ('PENDING', 'BUILDING', 'PUBLISHING')
    """)
    op.execute("CREATE INDEX publish_jobs_due ON publish_jobs (next_attempt_at) "
               "WHERE state IN ('PENDING', 'BUILDING', 'PUBLISHING')")
    op.execute("CREATE INDEX publish_jobs_portfolio ON publish_jobs (portfolio_id, created_at DESC)")
    op.execute("""
        CREATE TABLE publish_job_projects (
            job_id uuid NOT NULL REFERENCES publish_jobs(id) ON DELETE CASCADE,
            project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            name text NOT NULL,
            -- REUSED: a valid image already matches. BUILD: a deployment was requested.
            plan text NOT NULL CHECK (plan IN ('REUSED', 'BUILD')),
            deployment_id uuid REFERENCES deployments(id),
            state text NOT NULL CHECK (state IN
                ('READY', 'SUBMITTING', 'QUEUED', 'VALIDATING', 'BUILDING', 'FAILED')),
            failure_detail text,
            PRIMARY KEY (job_id, project_id)
        )
    """)
    # The version the public site serves. Written only after the S3 pointer changed.
    op.execute("ALTER TABLE portfolios ADD COLUMN static_job_id uuid REFERENCES publish_jobs(id)")


def downgrade():
    op.execute("ALTER TABLE portfolios DROP COLUMN static_job_id")
    op.drop_table("publish_job_projects")
    op.drop_table("publish_jobs")
