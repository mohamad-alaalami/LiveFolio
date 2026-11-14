"""Database operations that run inside the caller's transaction."""

from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb


def save_draft(
    db: Connection, owner_id: UUID, portfolio_id: UUID, content: dict
) -> bool:
    result = db.execute(
        """
        UPDATE portfolios
        SET draft = %s
        WHERE id = %s AND owner_id = %s
        """,
        (Jsonb(content), portfolio_id, owner_id),
    )
    return result.rowcount == 1


def publish_draft(db: Connection, owner_id: UUID, portfolio_id: UUID, snapshot: dict | None = None) -> bool:
    # PostgreSQL locks the row during UPDATE. The slot and snapshot used by
    # these expressions come from the same row version, even during retries.
    content = Jsonb(snapshot) if snapshot is not None else None
    result = db.execute(
        """
        UPDATE portfolios
        SET published_1 = CASE WHEN active_slot = 1 THEN published_1 ELSE COALESCE(%s::jsonb, draft) END,
            published_2 = CASE WHEN active_slot = 1 THEN COALESCE(%s::jsonb, draft) ELSE published_2 END,
            active_slot = CASE WHEN active_slot = 1 THEN 2 ELSE 1 END,
            is_published = true
        WHERE id = %s AND owner_id = %s AND NOT is_disabled
        """,
        (content, content, portfolio_id, owner_id),
    )
    return result.rowcount == 1


def rollback_publication(db: Connection, owner_id: UUID, portfolio_id: UUID) -> bool:
    result = db.execute(
        """
        UPDATE portfolios
        SET active_slot = 3 - active_slot
        WHERE id = %s AND owner_id = %s
          AND is_published AND NOT is_disabled
          AND published_1 IS NOT NULL AND published_2 IS NOT NULL
        """,
        (portfolio_id, owner_id),
    )
    return result.rowcount == 1


def read_published_portfolio(db: Connection, subdomain: str) -> tuple[UUID, dict] | None:
    row = db.execute(
        """
        SELECT id, CASE active_slot WHEN 1 THEN published_1 WHEN 2 THEN published_2 END
        FROM portfolios
        WHERE subdomain = %s AND is_published AND NOT is_disabled
        """,
        (subdomain,),
    ).fetchone()
    return row if row is not None and row[1] is not None else None


def read_published(db: Connection, subdomain: str) -> dict | None:
    row = read_published_portfolio(db, subdomain)
    return row[1] if row else None


def lock_preview_operations(db: Connection, portfolio_id: UUID) -> None:
    # Serialize visit/launch and admin stop across platform API processes.
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
               (f"public-preview:{portfolio_id}",))
