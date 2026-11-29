"""Portfolio-scoped settings (first use: GitHub token metadata).

A per-portfolio jsonb column kept out of the draft and the published snapshots: these
are operator settings (which GitHub login owns the token, the secret's name), never
part of what visitors see. The token itself lives in Secrets Manager.
"""
from alembic import op

revision = "0012_portfolio_settings"
down_revision = "0011_retire_classic_split"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE portfolios
            ADD COLUMN settings jsonb NOT NULL DEFAULT '{}'::jsonb,
            ADD CONSTRAINT valid_portfolio_settings CHECK (jsonb_typeof(settings) = 'object')
    """)


def downgrade():
    op.execute("""
        ALTER TABLE portfolios
            DROP CONSTRAINT valid_portfolio_settings,
            DROP COLUMN settings
    """)
