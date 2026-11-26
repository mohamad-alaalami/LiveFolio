"""Platform admin routes. Preview operations are delegated to Hijazi's service."""

import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.exceptions import BotoCoreError
from botocore.httpsession import URLLib3Session
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

from authorization import Identity, require_admin
from portfolio_entry import Database
from portfolio_storage import lock_preview_operations

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])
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
def overview(db: Database, response: Response,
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


# Use the existing per-project and per-job reads until J10 supplies a bulk
# status API. A partial scan cannot provide a correct dashboard total.
STATUS_LIMIT = 12


class OverviewBuildStatus(BaseModel):
    jobId: str
    projectId: UUID
    portfolioId: UUID | None = None
    state: Literal["QUEUED", "VALIDATING", "BUILDING", "IMAGE_READY", "FAILED"]


class OverviewPreviewStatus(PreviewState):
    portfolioId: UUID | None = None


def read_overview_status(lookup):
    kind, portfolio_id, project_id, job_id = lookup
    try:
        if kind == "preview":
            state = OverviewPreviewStatus.model_validate(
                preview_request("GET", f"/v1/previews/{project_id}")
            )
        else:
            state = OverviewBuildStatus.model_validate(
                preview_request("GET", f"/v1/deployments/{job_id}")
            )
            if state.jobId != job_id:
                return None
        if state.projectId == project_id and state.portfolioId in (None, portfolio_id):
            return state.state
    except (HTTPException, ValidationError):
        return None


@router.get("/overview/summary")
def overview_summary(db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    users, published, recorded_failures = db.execute("""
        SELECT (SELECT count(*) FROM users),
               (SELECT count(*) FROM portfolios WHERE is_published AND NOT is_disabled),
               (SELECT count(*) FROM deployments WHERE build_state = 'FAILED')
    """).fetchone()
    projects = db.execute("""
        SELECT portfolio_id, id FROM projects
        WHERE kind = 'live' AND current_deployment_id IS NOT NULL
        ORDER BY id LIMIT %s
    """, (STATUS_LIMIT + 1,)).fetchall()
    pending = db.execute("""
        SELECT p.portfolio_id, d.project_id, d.build_job_id
        FROM deployments d JOIN projects p ON p.id = d.project_id
        WHERE d.build_state IN ('QUEUED', 'VALIDATING', 'BUILDING')
          AND d.build_job_id IS NOT NULL
        ORDER BY d.id LIMIT %s
    """, (STATUS_LIMIT + 1,)).fetchall()
    recent = db.execute("""
        SELECT d.id, f.subdomain, p.details->>'name', d.created_at,
               COALESCE(d.build_state, CASE WHEN d.has_artifact THEN 'IMAGE_READY' END) AS state,
               d.build_job_id
        FROM deployments d JOIN projects p ON p.id = d.project_id
        JOIN portfolios f ON f.id = p.portfolio_id
        ORDER BY d.created_at DESC, d.id DESC LIMIT 10
    """).fetchall()
    # Release the read transaction before waiting for network results.
    db.commit()

    preview_lookups = [("preview", portfolio_id, project_id, None)
                       for portfolio_id, project_id in projects] if len(projects) <= STATUS_LIMIT else []
    build_lookups = [("build", *job) for job in pending] if len(pending) <= STATUS_LIMIT else []
    with ThreadPoolExecutor(max_workers=8) as workers:
        states = list(workers.map(read_overview_status, preview_lookups + build_lookups))

    preview_states = states[:len(preview_lookups)]
    build_states = states[len(preview_lookups):]
    current_builds = {lookup[3]: state for lookup, state in zip(build_lookups, build_states) if state is not None}
    running = None
    if len(preview_states) == len(projects) and None not in preview_states:
        # Hijazi's ECS RUNNING event moves a preview into HEALTH_CHECKING.
        running = sum(state in ("HEALTH_CHECKING", "READY") for state in preview_states)
    failed = None
    if len(build_states) == len(pending) and None not in build_states:
        failed = recorded_failures + build_states.count("FAILED")

    return {
        "users": users,
        "publishedPortfolios": published,
        "runningPreviews": running,
        "failedDeployments": failed,
        "recentActivity": [
            {"id": deployment_id, "portfolio": portfolio, "project": project, "createdAt": created_at,
             "state": current_builds.get(job_id, state)}
            for deployment_id, portfolio, project, created_at, state, job_id in recent
        ],
    }


class PortfolioVisibility(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    disabled: bool


@router.get("/users")
def list_users(
    db: Database, response: Response,
    q: Annotated[str, Query(max_length=128)] = "",
    status: Literal["all", "published", "disabled", "unpublished", "no-portfolio"] = "all",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    response.headers["Cache-Control"] = "no-store"
    status_filter = {
        "all": "TRUE",
        "published": "p.is_published AND NOT p.is_disabled",
        "disabled": "p.is_disabled",
        "unpublished": "NOT p.is_published AND NOT p.is_disabled",
        "no-portfolio": "p.id IS NULL",
    }[status]
    term = q.strip()
    rows = db.execute(f"""
        SELECT u.id, u.cognito_subject, p.id, p.subdomain, p.is_published, p.is_disabled
        FROM users u LEFT JOIN portfolios p ON p.owner_id = u.id
        WHERE ({status_filter})
          AND (%s = '' OR strpos(lower(u.cognito_subject), lower(%s)) > 0
               OR strpos(lower(p.subdomain), lower(%s)) > 0)
        ORDER BY p.subdomain NULLS LAST, u.id LIMIT %s OFFSET %s
    """, (term, term, term, limit + 1, offset)).fetchall()

    return {
        "items": [
            {"id": user_id, "subject": subject, "portfolio": (
                {"id": portfolio_id, "subdomain": subdomain, "published": published, "disabled": disabled}
                if portfolio_id is not None else None
            )}
            for user_id, subject, portfolio_id, subdomain, published, disabled in rows[:limit]
        ],
        "hasMore": len(rows) > limit,
    }


@router.put("/portfolios/{portfolio_id}/visibility")
def set_portfolio_visibility(portfolio_id: UUID, body: PortfolioVisibility, admin: Admin, db: Database,
                             response: Response):
    response.headers["Cache-Control"] = "no-store"
    # Serialize admin actions and owner publication changes on the same row.
    row = db.execute("""
        SELECT subdomain, is_published, is_disabled
        FROM portfolios WHERE id = %s FOR UPDATE
    """, (portfolio_id,)).fetchone()
    if row is None:
        raise HTTPException(404)
    subdomain, published, disabled = row
    if disabled != body.disabled:
        if body.disabled and not published:
            raise HTTPException(409)
        db.execute("UPDATE portfolios SET is_disabled = %s WHERE id = %s", (body.disabled, portfolio_id))
        db.execute("""
            INSERT INTO portfolio_audit_events (portfolio_id, actor_issuer, actor_subject, action)
            VALUES (%s, %s, %s, %s)
        """, (portfolio_id, admin.issuer, admin.subject, "DISABLED" if body.disabled else "RESTORED"))
        # The public site is static: take it down, or bring it back, in the CDN's origin too.
        from publish_pipeline import enqueue_sync
        enqueue_sync(db, portfolio_id)
    return {"id": portfolio_id, "subdomain": subdomain, "published": published, "disabled": body.disabled}


def read_policy(method, body=None):
    try:
        return RuntimePolicy.model_validate(preview_request(method, "/v1/runtime-policy", body))
    except ValidationError:
        raise HTTPException(503) from None


@router.get("/runtime-policy")
def get_policy(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return read_policy("GET")


@router.put("/runtime-policy")
def put_policy(policy: RuntimePolicy, admin: Admin, response: Response):
    response.headers["Cache-Control"] = "no-store"
    logger.info("Admin runtime policy update requested by %s", admin.subject)
    updated = read_policy("PUT", policy.model_dump())
    if updated != policy:
        raise HTTPException(503)
    logger.info("Admin runtime policy updated by %s", admin.subject)
    return updated


def live_portfolio(db, project_id):
    row = db.execute("SELECT portfolio_id FROM projects WHERE id = %s AND kind = 'live'", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(404)
    return row[0]


PreviewSessionId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]
active_preview_states = ("STARTING", "HEALTH_CHECKING", "READY", "STOPPING")
container_page_size = 12


class ContainerStatus(OverviewPreviewStatus):
    previewSessionId: PreviewSessionId | None = None
    startedAt: AwareDatetime | None = None
    taskArn: str | None = None


class StopPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    previewSessionId: PreviewSessionId


def checked_state(method, path, portfolio_id, project_id, body=None):
    try:
        state = ContainerStatus.model_validate(preview_request(method, path, body))
    except ValidationError:
        raise HTTPException(503) from None
    if state.projectId != project_id or state.portfolioId not in (None, portfolio_id):
        raise HTTPException(503)
    if state.state in active_preview_states and state.portfolioId != portfolio_id:
        raise HTTPException(503)
    return state


def read_container(row, now):
    project_id, portfolio_id, name, subdomain, owner = row
    preview = checked_state("GET", f"/v1/previews/{project_id}", portfolio_id, project_id)
    if preview.state not in active_preview_states or not preview.taskArn:
        return None
    return {
        "projectId": project_id,
        "project": name,
        "portfolio": subdomain,
        "owner": owner,
        "state": preview.state,
        "previewSessionId": preview.previewSessionId,
        "runtimeSeconds": max(0, int((now - preview.startedAt).total_seconds())) if preview.startedAt else None,
    }


@router.get("/containers")
def list_containers(db: Database, response: Response, offset: Annotated[int, Query(ge=0)] = 0):
    response.headers["Cache-Control"] = "no-store"
    rows = db.execute("""
        SELECT p.id, p.portfolio_id, p.details->>'name', f.subdomain, u.cognito_subject
        FROM projects p JOIN portfolios f ON p.portfolio_id = f.id
        JOIN users u ON u.id = f.owner_id
        WHERE p.kind = 'live' AND p.current_deployment_id IS NOT NULL
        ORDER BY f.subdomain, p.id LIMIT %s OFFSET %s
    """, (container_page_size + 1, offset)).fetchall()
    db.commit()
    now = datetime.now(timezone.utc)
    with ThreadPoolExecutor(max_workers=6) as workers:
        items = [item for item in workers.map(lambda row: read_container(row, now), rows[:container_page_size])
                 if item is not None]
    return {"items": items, "hasMore": len(rows) > container_page_size}


@router.get("/projects/{project_id}/preview")
def get_preview(project_id: UUID, db: Database, response: Response) -> PreviewState:
    portfolio_id = live_portfolio(db, project_id)
    response.headers["Cache-Control"] = "no-store"
    return checked_state("GET", f"/v1/previews/{project_id}", portfolio_id, project_id)


@router.post("/projects/{project_id}/stop")
def stop_preview(project_id: UUID, body: StopPreview, admin: Admin, db: Database,
                 response: Response) -> PreviewState:
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = live_portfolio(db, project_id)
    lock_preview_operations(db, portfolio_id)
    selected = checked_state("GET", f"/v1/previews/{project_id}", portfolio_id, project_id)
    if selected.previewSessionId != body.previewSessionId or not selected.taskArn:
        raise HTTPException(409)
    if selected.state in ("STOPPING", "STOPPED"):
        return selected
    if selected.state not in active_preview_states:
        raise HTTPException(409)
    request_id = uuid4()
    logger.info("Admin %s issuer=%s requested preview stop request=%s project=%s session=%s",
                admin.subject, admin.issuer, request_id, project_id, body.previewSessionId)
    stopped = checked_state("POST", "/v1/previews/stop", portfolio_id, project_id, {
        "requestId": str(request_id), "portfolioId": str(portfolio_id), "projectId": str(project_id),
    })
    if stopped.state not in ("STOPPING", "STOPPED") or stopped.previewSessionId != body.previewSessionId:
        raise HTTPException(503)
    logger.info("Preview stop request=%s result=%s", request_id, stopped.state)
    return stopped
