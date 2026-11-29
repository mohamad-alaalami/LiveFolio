"""The "Ask about me" chatbot: anonymous visitor questions and daily usage counters.

chat_questions keeps what visitors asked (no names, emails or IP addresses) for 30 days,
so the owner can see what to add to the portfolio. chat_usage counts questions per day,
per portfolio and per anonymous visitor key (a hash), to enforce the daily limits.
The chatbot's settings (on/off, private notes, resume text, cached READMEs) live in
portfolios.settings, next to the other operator-only settings.
"""
from alembic import op

revision = "0013_chatbot"
down_revision = "0012_portfolio_settings"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE chat_questions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            portfolio_id uuid NOT NULL REFERENCES portfolios (id) ON DELETE CASCADE,
            asked_at timestamptz NOT NULL DEFAULT now(),
            question text NOT NULL CHECK (length(question) BETWEEN 1 AND 500),
            answered boolean NOT NULL
        )
    """)
    op.execute("CREATE INDEX chat_questions_recent_idx ON chat_questions (portfolio_id, asked_at DESC)")
    op.execute("""
        CREATE TABLE chat_usage (
            portfolio_id uuid NOT NULL REFERENCES portfolios (id) ON DELETE CASCADE,
            day date NOT NULL,
            visitor text NOT NULL CHECK (length(visitor) BETWEEN 1 AND 64),
            count integer NOT NULL DEFAULT 0 CHECK (count >= 0),
            PRIMARY KEY (portfolio_id, day, visitor)
        )
    """)


def downgrade():
    op.execute("DROP TABLE chat_usage")
    op.execute("DROP TABLE chat_questions")
