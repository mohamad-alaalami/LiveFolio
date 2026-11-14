"""Add editable project details and retain retired project references."""

from alembic import op

revision = "0002_project_editor"
down_revision = "0001_portfolio_schema"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE projects
        ADD COLUMN details jsonb NOT NULL DEFAULT '{}'
            CHECK (jsonb_typeof(details) = 'object'),
        ADD COLUMN retired boolean NOT NULL DEFAULT false
    """)


def downgrade():
    op.drop_column("projects", "retired")
    op.drop_column("projects", "details")
