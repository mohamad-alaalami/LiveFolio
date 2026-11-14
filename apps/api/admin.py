"""Platform admin routes. Preview operations are delegated to Hijazi's service."""

import json
import logging
import os
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.exceptions import BotoCoreError
from botocore.httpsession import URLLib3Session
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from authorization import Identity, require_admin
from portfolio_entry import Database

router = APIRouter(prefix="/api/admin")
Admin = Annotated[Identity, Depends(require_admin)]
logger = logging.getLogger("uvicorn.error")


class RuntimePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    activationMode: Literal["PREWARM_ALL", "PREWARM_FIRST_N", "MANUAL", "DISABLED"]
    prewarmProjectCount: int = Field(ge=0, le=100)
    maxRunningContainersPerPortfolio: int = Field(ge=1, le=100)
    allowActiveOverflow: bool
    idleTimeoutMinutes: int = Field(ge=5, le=10)
    replacementPolicy: Literal["INACTIVE_LRU"]
    heartbeatIntervalSeconds: int = Field(ge=10, le=60)
    sessionExpirationSeconds: int = Field(ge=30, le=300)
    startupTimeoutSeconds: int = Field(ge=30, le=900)

    @model_validator(mode="after")
    def check_session_timing(self):
        if self.sessionExpirationSeconds <= self.heartbeatIntervalSeconds:
            raise ValueError("Session expiration must exceed the heartbeat interval.")
        return self


class PreviewState(BaseModel):
    projectId: UUID
    state: Literal["QUEUED", "VALIDATING", "BUILDING", "IMAGE_READY", "STARTING",
                   "HEALTH_CHECKING", "READY", "STOPPING", "STOPPED", "FAILED"]


def preview_request(method: str, path: str, payload: dict | None = None, *, expected_errors=()):
    # Dokmak supplies the approved IAM-protected API Gateway URL and EC2 role.
    base = os.getenv("PREVIEW_API_BASE_URL", "").rstrip("/")
    region = os.getenv("PREVIEW_API_REGION")
    parsed = urlsplit(base)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.query or parsed.fragment or not region:
        raise HTTPException(503)
    body = json.dumps(payload).encode() if payload is not None else None
    request = AWSRequest(method=method, url=base + path, data=body,
                         headers={"Content-Type": "application/json"} if body else {})
    session = URLLib3Session(timeout=5)
    try:
        credentials = boto3.Session().get_credentials()
        if credentials is None:
            raise HTTPException(503)
        SigV4Auth(credentials.get_frozen_credentials(), "execute-api", region).add_auth(request)
        upstream = session.send(request.prepare())
        if upstream.status_code in expected_errors:
            raise HTTPException(upstream.status_code)
        if not 200 <= upstream.status_code < 300:
            raise HTTPException(503)
        return None if upstream.status_code == 204 else json.loads(upstream.content)
    except (BotoCoreError, ValueError):
        raise HTTPException(503) from None
    finally:
        session.close()


@router.get("/overview")
def overview(_admin: Admin, db: Database, response: Response,
             limit: Annotated[int, Query(ge=1, le=100)] = 25,
             offset: Annotated[int, Query(ge=0)] = 0):
    response.headers["Cache-Control"] = "no-store"
    counts = db.execute("""
        SELECT (SELECT count(*) FROM users), (SELECT count(*) FROM portfolios),
               (SELECT count(*) FROM projects WHERE NOT retired), (SELECT count(*) FROM deployments)
    """).fetchone()
    portfolios = db.execute("""
        SELECT id, subdomain, is_published, is_disabled
        FROM portfolios ORDER BY subdomain LIMIT %s OFFSET %s
    """, (limit, offset)).fetchall()
    projects = db.execute("""
        SELECT p.id, p.details->>'name', p.kind, f.subdomain,
               p.current_deployment_id IS NOT NULL
        FROM projects p JOIN portfolios f ON f.id = p.portfolio_id
        WHERE NOT p.retired ORDER BY f.subdomain, p.id LIMIT %s OFFSET %s
    """, (limit, offset)).fetchall()
    deployments = db.execute("""
        SELECT d.id, p.id, p.details->>'name', f.subdomain, d.created_at,
               d.commit_sha, p.current_deployment_id IS NOT DISTINCT FROM d.id
        FROM deployments d JOIN projects p ON p.id = d.project_id
        JOIN portfolios f ON f.id = p.portfolio_id
        ORDER BY d.created_at DESC, d.id LIMIT %s OFFSET %s
    """, (limit, offset)).fetchall()
    return {
        "deployments": [dict(zip(("id", "projectId", "name", "portfolio", "createdAt", "commit", "current"), row))
                        for row in deployments],
        "counts": dict(zip(("accounts", "portfolios", "projects", "deployments"), counts)),
        "portfolios": [dict(zip(("id", "subdomain", "published", "disabled"), row)) for row in portfolios],
        "projects": [dict(zip(("id", "name", "kind", "portfolio", "deployed"), row)) for row in projects],
    }


def read_policy(method, body=None):
    try:
        return RuntimePolicy.model_validate(preview_request(method, "/v1/runtime-policy", body))
    except ValidationError:
        raise HTTPException(503) from None


@router.get("/runtime-policy")
def get_policy(_admin: Admin, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return read_policy("GET")


@router.put("/runtime-policy")
def put_policy(policy: RuntimePolicy, admin: Admin, response: Response):
    response.headers["Cache-Control"] = "no-store"
    logger.info("Admin runtime policy update requested by %s", admin.subject)
    return read_policy("PUT", policy.model_dump())


def live_portfolio(db, project_id):
    row = db.execute("SELECT portfolio_id FROM projects WHERE id = %s AND kind = 'live'", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(404)
    return row[0]


def checked_state(method, path, project_id, body=None):
    try:
        state = PreviewState.model_validate(preview_request(method, path, body))
    except ValidationError:
        raise HTTPException(503) from None
    if state.projectId != project_id:
        raise HTTPException(503)
    return state


@router.get("/projects/{project_id}/preview")
def get_preview(project_id: UUID, _admin: Admin, db: Database, response: Response):
    live_portfolio(db, project_id)
    response.headers["Cache-Control"] = "no-store"
    return checked_state("GET", f"/v1/previews/{project_id}", project_id)


@router.post("/projects/{project_id}/stop")
def stop_preview(project_id: UUID, admin: Admin, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = live_portfolio(db, project_id)
    logger.info("Admin preview stop requested by %s for %s", admin.subject, project_id)
    return checked_state("POST", "/v1/previews/stop", project_id, {
        "requestId": str(uuid4()), "portfolioId": str(portfolio_id), "projectId": str(project_id),
    })
