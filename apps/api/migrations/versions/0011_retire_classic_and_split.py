"""Retire the Classic and Split templates: portfolios using them move to Index.

Index replaces both (a text-first layout that fills the screen). The draft, both published
snapshots and any unfinished publish job are rewritten, so nothing stored names a template
the API no longer accepts. Published portfolios that showed either get a static
re-projection so their public files match; owners do not need to publish again. A
portfolio that never chose a template already shows Index, the new default.
"""
from alembic import op

revision = "0011_retire_classic_split"
down_revision = "0010_retire_spotlight"
branch_labels = None
depends_on = None

RETIRED = "('classic', 'split')"
REPLACEMENT = "'\"index\"'"


def upgrade():
    # Queue the re-projection first, while the snapshots still say which sites changed.
    op.execute(f"""
        INSERT INTO publish_jobs (portfolio_id, action, state)
        SELECT id, 'sync', 'PENDING'
        FROM portfolios
        WHERE is_published AND active_slot IN (1, 2)
          AND (published_1->>'template' IN {RETIRED} OR published_2->>'template' IN {RETIRED})
        ON CONFLICT (portfolio_id, action)
        WHERE state IN ('PENDING', 'BUILDING', 'PUBLISHING')
        DO UPDATE SET updated_at = clock_timestamp(), next_attempt_at = now()
    """)
    for column in ("draft", "published_1", "published_2"):
        op.execute(f"""
            UPDATE portfolios SET {column} = jsonb_set({column}, '{{template}}', {REPLACEMENT}::jsonb)
            WHERE {column}->>'template' IN {RETIRED}
        """)
    op.execute(f"""
        UPDATE publish_jobs SET snapshot = jsonb_set(snapshot, '{{template}}', {REPLACEMENT}::jsonb)
        WHERE snapshot->>'template' IN {RETIRED}
    """)


def downgrade():
    # Which portfolios used Classic or Split is not kept; they stay on Index.
    pass
