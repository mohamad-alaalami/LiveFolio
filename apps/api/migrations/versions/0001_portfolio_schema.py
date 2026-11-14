"""Create users, portfolios, projects, and deployment records."""

from alembic import op

revision = "0001_portfolio_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE users (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            cognito_issuer text NOT NULL CHECK (btrim(cognito_issuer) <> ''),
            cognito_subject text NOT NULL CHECK (btrim(cognito_subject) <> ''),
            UNIQUE (cognito_issuer, cognito_subject)
        )
    """)
    op.execute("""
        CREATE TABLE portfolios (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            owner_id uuid NOT NULL UNIQUE REFERENCES users (id),
            subdomain text NOT NULL UNIQUE,
            draft jsonb NOT NULL DEFAULT '{}',
            published_1 jsonb,
            published_2 jsonb,
            active_slot smallint,
            is_published boolean NOT NULL DEFAULT false,
            is_disabled boolean NOT NULL DEFAULT false,
            CONSTRAINT valid_subdomain CHECK (
                subdomain COLLATE "C" ~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$'
            ),
            CONSTRAINT valid_portfolio_content CHECK (
                jsonb_typeof(draft) = 'object'
                AND (published_1 IS NULL OR jsonb_typeof(published_1) = 'object')
                AND (published_2 IS NULL OR jsonb_typeof(published_2) = 'object')
            ),
            CONSTRAINT valid_active_slot CHECK (
                CASE
                    WHEN active_slot IS NULL THEN published_1 IS NULL AND published_2 IS NULL
                    WHEN active_slot = 1 THEN published_1 IS NOT NULL
                    WHEN active_slot = 2 THEN published_1 IS NOT NULL AND published_2 IS NOT NULL
                    ELSE false
                END
            ),
            CONSTRAINT published_requires_snapshot CHECK (
                NOT is_published OR active_slot IS NOT NULL
            )
        )
    """)
    op.execute("""
        CREATE TABLE projects (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            portfolio_id uuid NOT NULL REFERENCES portfolios (id),
            kind text NOT NULL CHECK (kind IN ('regular', 'live')),
            github_url text,
            current_deployment_id uuid,
            current_deployment_requires_artifact boolean GENERATED ALWAYS AS (true) STORED,
            CONSTRAINT regular_projects_have_no_deployment CHECK (
                kind = 'live' OR current_deployment_id IS NULL
            )
        )
    """)
    op.execute("CREATE INDEX projects_portfolio_idx ON projects (portfolio_id)")
    op.execute("""
        CREATE TABLE deployments (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            project_id uuid NOT NULL REFERENCES projects (id),
            created_at timestamptz NOT NULL DEFAULT now(),
            commit_sha text,
            image_ref text,
            has_artifact boolean GENERATED ALWAYS AS (image_ref IS NOT NULL) STORED,
            CONSTRAINT deployment_artifact_pair CHECK (
                (commit_sha IS NULL AND image_ref IS NULL)
                OR (
                    commit_sha IS NOT NULL AND btrim(commit_sha) <> ''
                    AND image_ref IS NOT NULL AND btrim(image_ref) <> ''
                )
            ),
            UNIQUE (project_id, id, has_artifact)
        )
    """)
    op.execute("""
        ALTER TABLE projects ADD CONSTRAINT current_deployment_belongs_to_project
        FOREIGN KEY (id, current_deployment_id, current_deployment_requires_artifact)
            REFERENCES deployments (project_id, id, has_artifact)
    """)


def downgrade():
    op.drop_constraint("current_deployment_belongs_to_project", "projects", type_="foreignkey")
    op.drop_table("deployments")
    op.drop_table("projects")
    op.drop_table("portfolios")
    op.drop_table("users")
