"""Owner-scoped GitHub token for private-repo live builds and Lumi README reads.

One fine-grained Personal Access Token per portfolio, stored as a Secrets Manager string.
The token is sent to Secrets Manager by the backend's IAM role, then referenced by ARN by
the preview build (CodeBuild reads it at build time). The token value is never returned
to the frontend; only the GitHub login it belongs to.

Enabled by GITHUB_TOKEN_SECRET_PREFIX (e.g. "/livefolio/dev/platform/github-tokens/").
Unset locally: the endpoints answer 503 and the feature is off.
"""

import json
import os
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb

from portfolio_entry import Database, Owner
from project_editor import owner_portfolio

router = APIRouter(prefix="/api/portfolio")


def _prefix() -> str:
    return os.getenv("GITHUB_TOKEN_SECRET_PREFIX", "").rstrip("/")


def _secret_name(portfolio_id) -> str:
    prefix = _prefix()
    if not prefix:
        raise HTTPException(503)
    return f"{prefix}/{portfolio_id}"


def _secrets_client():
    return boto3.client("secretsmanager", region_name=os.getenv("MONITORING_AWS_REGION") or "us-east-1",
                        config=Config(connect_timeout=3, read_timeout=8, retries={"max_attempts": 2}))


class TokenBody(BaseModel):
    # A GitHub PAT is 40+ chars; the ghp_ prefix is the common one but fine-grained starts
    # with github_pat_. Accept anything non-empty and defer judgement to GitHub itself.
    token: str = Field(min_length=20, max_length=400)


def _github_login(token: str) -> str:
    request = Request("https://api.github.com/user", headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "livefolio-api/1.0",
    })
    try:
        with urlopen(request, timeout=8) as response:
            body = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        if error.code == 401:
            raise HTTPException(422, detail={"error": {"code": "github_token_invalid", "message": "GitHub did not accept that token."}}) from None
        raise HTTPException(502, detail={"error": {"code": "github_unavailable", "message": "GitHub did not answer."}}) from None
    except (URLError, TimeoutError, OSError):
        raise HTTPException(502, detail={"error": {"code": "github_unavailable", "message": "GitHub did not answer."}}) from None
    login = body.get("login")
    if not login:
        raise HTTPException(502, detail={"error": {"code": "github_unavailable", "message": "GitHub did not return a login."}})
    return login


@router.get("/github-token")
def get_github_token(identity: Owner, db: Database, response: Response):
    """Status only: never returns the token value."""
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = owner_portfolio(db, identity)
    row = db.execute("SELECT settings->>'githubLogin' FROM portfolios WHERE id = %s", (portfolio_id,)).fetchone()
    return {"connected": bool(row and row[0]), "login": (row and row[0]) or None}


@router.put("/github-token", status_code=200)
def put_github_token(body: TokenBody, identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = owner_portfolio(db, identity)
    name = _secret_name(portfolio_id)
    login = _github_login(body.token.strip())
    client = _secrets_client()
    try:
        try:
            client.create_secret(Name=name, SecretString=body.token.strip(), Tags=[
                {"Key": "Project", "Value": "livefolio"},
                {"Key": "Workstream", "Value": "Platform"},
                {"Key": "PortfolioId", "Value": str(portfolio_id)},
            ])
        except ClientError as error:
            if error.response["Error"]["Code"] != "ResourceExistsException":
                raise
            client.put_secret_value(SecretId=name, SecretString=body.token.strip())
    except (ClientError, BotoCoreError):
        raise HTTPException(503) from None
    db.execute("""
        UPDATE portfolios SET settings = COALESCE(settings, '{}'::jsonb)
            || jsonb_build_object('githubLogin', %s::text, 'githubSecretName', %s::text)
        WHERE id = %s
    """, (login, name, portfolio_id))
    return {"connected": True, "login": login}


@router.delete("/github-token", status_code=204, response_class=Response)
def delete_github_token(identity: Owner, db: Database):
    portfolio_id = owner_portfolio(db, identity)
    row = db.execute("SELECT settings->>'githubSecretName' FROM portfolios WHERE id = %s", (portfolio_id,)).fetchone()
    if row and row[0]:
        try:
            _secrets_client().delete_secret(SecretId=row[0], ForceDeleteWithoutRecovery=True)
        except (ClientError, BotoCoreError):
            pass  # already gone or unreachable: still remove the local record
    db.execute("UPDATE portfolios SET settings = COALESCE(settings, '{}'::jsonb) - 'githubLogin' - 'githubSecretName' WHERE id = %s",
               (portfolio_id,))
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


def github_secret_name_for(db, portfolio_id: UUID) -> str | None:
    """For the publish pipeline: returns the secret NAME (and thus ARN prefix) or None."""
    row = db.execute("SELECT settings->>'githubSecretName' FROM portfolios WHERE id = %s",
                     (portfolio_id,)).fetchone()
    return (row and row[0]) or None
