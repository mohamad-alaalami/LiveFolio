"""Record administrative changes to portfolio visibility."""

from alembic import op

revision = "0004_portfolio_audit"
down_revision = "0003_project_build_jobs"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE portfolio_audit_events (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            portfolio_id uuid NOT NULL REFERENCES portfolios (id),
            actor_issuer text NOT NULL,
            actor_subject text NOT NULL,
            action text NOT NULL CHECK (action IN ('DISABLED', 'RESTORED')),
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE INDEX portfolio_audit_events_portfolio_idx
        ON portfolio_audit_events (portfolio_id, created_at DESC)
    """)


def downgrade():
    op.drop_table("portfolio_audit_events")
