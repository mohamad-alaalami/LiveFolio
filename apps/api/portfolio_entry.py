import os
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from psycopg import Connection, errors
from psycopg.types.json import Jsonb

from authorization import Identity, authenticated_identity

router = APIRouter(prefix="/api/portfolio")


class PortfolioEntry(BaseModel):
    id: UUID
    subdomain: str


Subdomain = Annotated[str, Field(pattern=r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")]


class CreatePortfolio(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subdomain: Subdomain
    template: Literal["classic", "split", "bold", "index", "showcase", "console", "bento"] = "classic"


def portfolio_db():
    # Platform deployment injects DATABASE_URL for private RDS PostgreSQL.
    # Local development uses the same migrations and queries against local PostgreSQL.
    url = os.getenv("DATABASE_URL")
    if not url:
        raise HTTPException(503)
    try:
        with psycopg.connect(url, connect_timeout=5) as connection:
            yield connection
    except psycopg.OperationalError:
        raise HTTPException(503) from None


Owner = Annotated[Identity, Depends(authenticated_identity)]
Database = Annotated[Connection, Depends(portfolio_db, scope="function")]


def find_portfolio(db: Connection, identity: Identity) -> PortfolioEntry | None:
    row = db.execute(
        """
        SELECT p.id, p.subdomain
        FROM portfolios p JOIN users u ON u.id = p.owner_id
        WHERE u.cognito_issuer = %s AND u.cognito_subject = %s
        """,
        (identity.issuer, identity.subject),
    ).fetchone()
    return PortfolioEntry(id=row[0], subdomain=row[1]) if row else None


@router.get("", response_model=PortfolioEntry | None)
def get_portfolio(identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return find_portfolio(db, identity)


@router.post("", response_model=PortfolioEntry)
def create_portfolio(body: CreatePortfolio, identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    # Lock the account row through the upsert so two creates for one account serialize.
    owner_id = db.execute(
        """
        INSERT INTO users (cognito_issuer, cognito_subject) VALUES (%s, %s)
        ON CONFLICT (cognito_issuer, cognito_subject)
        DO UPDATE SET cognito_subject = EXCLUDED.cognito_subject
        RETURNING id
        """,
        (identity.issuer, identity.subject),
    ).fetchone()[0]
    existing = find_portfolio(db, identity)
    if existing:
        return existing

    # Keep platform hostnames supplied by Dokmak unavailable for portfolio claims.
    reserved = {name.strip().lower() for name in os.getenv("RESERVED_PORTFOLIO_SUBDOMAINS", "").split(",")}
    if body.subdomain in reserved:
        raise HTTPException(409)
    try:
        row = db.execute(
            "INSERT INTO portfolios (owner_id, subdomain, draft) VALUES (%s, %s, %s) RETURNING id, subdomain",
            (owner_id, body.subdomain, Jsonb({"template": body.template})),
        ).fetchone()
    except errors.UniqueViolation:
        raise HTTPException(409) from None
    response.status_code = 201
    return PortfolioEntry(id=row[0], subdomain=row[1])
