"""Public portfolio runtime routes backed by the private preview service."""

import re
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from admin import PreviewState, preview_request
from portfolio_storage import lock_preview_operations
from portfolio_entry import Database, Subdomain
from publication import no_cache, public_path, published_live_projects, published_portfolio

router = APIRouter(prefix=public_path + "/{subdomain}/preview")
SessionId = Annotated[str, Field(pattern=r"^vs-[0-9a-f]{32}$")]
cloudfront_host = re.compile(r"[a-z0-9]+\.cloudfront\.net")


@router.get("/configuration")
def configuration(subdomain: Subdomain, db: Database, response: Response):
    response.headers.update(no_cache)
    portfolio_id, snapshot = published_portfolio(db, subdomain)
    projects = published_live_projects(db, portfolio_id, snapshot)
    from admin import RuntimePolicy
    policy = private_response(RuntimePolicy, "GET", "/v1/runtime-policy")
    count = (policy.maxRunningContainersPerPortfolio if policy.activationMode == "PREWARM_ALL"
             else min(policy.prewarmProjectCount, policy.maxRunningContainersPerPortfolio)
             if policy.activationMode == "PREWARM_FIRST_N" else 0)
    return {"activationMode": policy.activationMode, "autoStartProjectIds": projects[:count]}


class Visit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: UUID


class Launch(Visit):
    visitorSessionId: SessionId


class Heartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    visitorSessionId: SessionId
    activeProjectId: UUID | None = None


class RuntimeTimings(BaseModel):
    heartbeatIntervalSeconds: int = Field(ge=10, le=60)
    startupTimeoutSeconds: int = Field(ge=30, le=900)
    activationMode: Literal["PREWARM_ALL", "PREWARM_FIRST_N", "MANUAL", "DISABLED"] = "PREWARM_ALL"
    prewarmProjectCount: int = Field(default=0, ge=0, le=100)
    maxRunningContainersPerPortfolio: int = Field(default=5, ge=1, le=100)


class RuntimeVisit(BaseModel):
    portfolioId: UUID
    visitorSessionId: SessionId
    policy: RuntimeTimings


class DomainStatus(BaseModel):
    portfolioId: UUID
    projectId: UUID
    state: str


class RuntimeStatus(PreviewState):
    portfolioId: UUID | None = None
    previewUrl: str | None = None


def check_browser(request: Request) -> None:
    # The frontend calls the same origin. Reject cross-origin browser traffic
    # before it can trigger prewarming or replace a session's active project.
    if request.headers.get("Sec-Fetch-Site") not in (None, "same-origin"):
        raise HTTPException(403, headers=no_cache)


def private_response(model, method, path, payload=None, expected_errors=()):
    try:
        return model.model_validate(preview_request(method, path, payload, expected_errors=expected_errors))
    except ValidationError:
        raise HTTPException(503, headers=no_cache) from None


def domain_ready(portfolio_id, project_id):
    try:
        domain = private_response(DomainStatus, "GET", f"/v1/project-domains/{project_id}", expected_errors=(404,))
    except HTTPException as exc:
        if exc.status_code == 404:
            return False
        raise
    if domain.portfolioId != portfolio_id or str(domain.projectId) != str(project_id):
        raise HTTPException(503, headers=no_cache)
    return domain.state == "READY"


def require_project(db, subdomain, project_id):
    portfolio_id, snapshot = published_portfolio(db, subdomain)
    if str(project_id) not in published_live_projects(db, portfolio_id, snapshot):
        raise HTTPException(404, headers=no_cache)
    return portfolio_id


def deployment_bindings(db, portfolio_id, project_ids):
    # Resolve only successfully selected deployments for published projects.
    # Portfolio rollback changes presentation; runtime selection remains the
    # project's explicit successful Deploy/Redeploy, as in publication.py.
    rows = db.execute("""
        SELECT p.id, d.build_job_id FROM projects p
        JOIN deployments d ON d.id = p.current_deployment_id AND d.project_id = p.id
        WHERE p.portfolio_id = %s AND p.id = ANY(%s::uuid[])
    """, (portfolio_id, list(project_ids))).fetchall()
    bindings = {str(project): job for project, job in rows if job}
    if set(bindings) != set(map(str, project_ids)):
        raise HTTPException(503, headers=no_cache)
    return bindings


def public_status(status, portfolio_id, project_id):
    if status.projectId != project_id or (status.portfolioId != portfolio_id and
            (status.portfolioId is not None or status.state != "STOPPED")):
        raise HTTPException(503, headers=no_cache)
    if status.state != "READY":
        return {"state": status.state}
    try:
        url = urlsplit(status.previewUrl or "")
        if (url.scheme == "https" and cloudfront_host.fullmatch(url.netloc)
                and url.path in ("", "/") and not url.query and not url.fragment):
            return {"state": "READY", "url": f"https://{url.netloc}/"}
    except ValueError:
        pass
    raise HTTPException(503, headers=no_cache)


@router.post("/visit")
def visit_portfolio(subdomain: Subdomain, body: Visit, request: Request, db: Database, response: Response):
    check_browser(request)
    response.headers.update(no_cache)
    portfolio_id, snapshot = published_portfolio(db, subdomain)
    candidates = published_live_projects(db, portfolio_id, snapshot)
    if not candidates:
        return None
    with ThreadPoolExecutor(max_workers=8) as workers:
        ready = set(project for project, available in zip(candidates, workers.map(
            lambda project: domain_ready(portfolio_id, project), candidates
        )) if available)
    if not ready:
        return None

    lock_preview_operations(db, portfolio_id)
    current_portfolio, snapshot = published_portfolio(db, subdomain)
    if current_portfolio != portfolio_id:
        raise HTTPException(404, headers=no_cache)
    project_ids = [project for project in published_live_projects(db, portfolio_id, snapshot) if project in ready]
    if not project_ids:
        return None
    visit = private_response(RuntimeVisit, "POST", "/v1/portfolio-visits", {
        "requestId": str(uuid5(NAMESPACE_URL, f"{portfolio_id}/visit/{body.requestId}")),
        "portfolioId": str(portfolio_id),
        "projectIds": project_ids,
        "deploymentJobIds": deployment_bindings(db, portfolio_id, project_ids),
    })
    if visit.portfolioId != portfolio_id:
        raise HTTPException(503, headers=no_cache)
    return {"visitorSessionId": visit.visitorSessionId, **visit.policy.model_dump()}


@router.post("/projects/{project_id}/launch")
def launch(subdomain: Subdomain, project_id: UUID, body: Launch, request: Request, db: Database, response: Response):
    check_browser(request)
    response.headers.update(no_cache)
    portfolio_id = require_project(db, subdomain, project_id)
    if not domain_ready(portfolio_id, project_id):
        return {"state": "DOMAIN_PENDING"}
    lock_preview_operations(db, portfolio_id)
    if require_project(db, subdomain, project_id) != portfolio_id:
        raise HTTPException(404, headers=no_cache)
    status = private_response(RuntimeStatus, "POST", "/v1/previews/start", {
        "requestId": str(uuid5(NAMESPACE_URL, f"{portfolio_id}/{project_id}/launch/{body.requestId}")),
        "portfolioId": str(portfolio_id),
        "projectId": str(project_id),
        "visitorSessionId": body.visitorSessionId,
        "deploymentJobId": deployment_bindings(db, portfolio_id, [project_id])[str(project_id)],
    }, expected_errors=(403, 404, 409))
    result = public_status(status, portfolio_id, project_id)
    if result["state"] in {"READY", "STARTING", "HEALTH_CHECKING"}:
        db.execute("""
            INSERT INTO project_preview_launches (project_id, portfolio_id, request_id)
            VALUES (%s, %s, %s) ON CONFLICT (project_id, request_id) DO NOTHING
        """, (project_id, portfolio_id, body.requestId))
    return result


@router.get("/projects/{project_id}/status")
def status(subdomain: Subdomain, project_id: UUID, db: Database, response: Response):
    response.headers.update(no_cache)
    portfolio_id = require_project(db, subdomain, project_id)
    preview = private_response(RuntimeStatus, "GET", f"/v1/previews/{project_id}")
    return public_status(preview, portfolio_id, project_id)


@router.put("/heartbeat", status_code=204, response_class=Response)
def heartbeat(subdomain: Subdomain, body: Heartbeat, request: Request, db: Database):
    check_browser(request)
    project_id = body.activeProjectId
    portfolio_id = (require_project(db, subdomain, project_id) if project_id is not None
                    else published_portfolio(db, subdomain)[0])
    preview_request("PUT", "/v1/visitor-sessions/heartbeat", {
        "portfolioId": str(portfolio_id), "visitorSessionId": body.visitorSessionId,
        "activeProjectId": str(project_id) if project_id is not None else None,
    }, expected_errors=(403, 404, 409))
    return Response(status_code=204, headers=no_cache)
