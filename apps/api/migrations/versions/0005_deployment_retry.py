"""Link an administrative build retry to its original attempt and actor."""

from alembic import op

revision = "0005_deployment_retry"
down_revision = "0004_portfolio_audit"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE deployments ADD COLUMN retry_of uuid UNIQUE REFERENCES deployments (id),
            ADD COLUMN retry_actor_issuer text,
            ADD COLUMN retry_actor_subject text
    """)


def downgrade():
    op.drop_column("deployments", "retry_actor_subject")
    op.drop_column("deployments", "retry_actor_issuer")
    op.drop_column("deployments", "retry_of")
