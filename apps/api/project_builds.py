from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field, ValidationError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from admin import Admin, preview_request, router as admin_router
from github_token import github_secret_name_for
from portfolio_entry import Database, Owner
from project_editor import LiveSource, ProjectInput, owner_portfolio

router = APIRouter(prefix="/api/portfolio/projects")
build_path = "/{project_id}/deployment"
Pending = ("SUBMITTING", "QUEUED", "VALIDATING", "BUILDING")
BuildState = Literal["QUEUED", "VALIDATING", "BUILDING", "IMAGE_READY", "FAILED"]
JobId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]


class Accepted(BaseModel):
    requestId: UUID
    projectId: UUID
    jobId: JobId
    state: BuildState


class BuildStatus(BaseModel):
    jobId: JobId
    projectId: UUID
    portfolioId: UUID | None = None
    state: BuildState
    commitSha: str | None = None
    imageUri: str | None = None
    safeFailureReason: str | None = None
    codebuildBuildId: str | None = None  # finds the build's log stream (failure_explainer.py)


def lock_project(db, portfolio_id, project_id):
    row = db.execute("""
        SELECT kind, github_url, details, current_deployment_id
        FROM projects WHERE id = %s AND portfolio_id = %s AND NOT retired FOR UPDATE
    """, (project_id, portfolio_id)).fetchone()
    if row is None:
        raise HTTPException(404)
    if row[0] != "live":
        raise HTTPException(409)
    return row


def latest(db, project_id):
    return db.execute("""
        SELECT id, build_request, build_job_id, build_state FROM deployments
        WHERE project_id = %s AND build_state IS NOT NULL
        ORDER BY created_at DESC, id DESC LIMIT 1
    """, (project_id,)).fetchone()


def result(row, working):
    return {"state": row[3] if row else None, "hasDeployment": bool(working)}


CONFIG_KEYS = ("repositoryUrl", "revision", "dockerfilePath", "containerPort", "healthCheckPath", "environmentVariables")


def desired_build(db, portfolio_id, project_id, repo, details, working):
    """The build request the project's current settings call for (a new request ID each time).

    Raises ValidationError when the project is not a complete live project.
    """
    source = LiveSource.model_validate(details.get("source"))
    project = ProjectInput(name=details.get("name"), kind="live", repositoryUrl=repo, source=source)
    request_id = uuid4()
    secret_name = github_secret_name_for(db, portfolio_id)
    payload = {
        "version": 1, "requestId": str(request_id),
        # HJ requires a correlation ID. For an explicit one-project build,
        # use this operation ID. The portfolio-wide workflow supplies its own parent ID.
        "portfolioDeploymentId": str(request_id),
        "portfolioId": str(portfolio_id), "projectId": str(project_id),
        "repositoryUrl": str(project.repositoryUrl), **source.model_dump(),
        **({"githubTokenSecretName": secret_name} if secret_name else {}),
        "environmentVariables": details.get("environmentVariables", {}),
        "secretNames": details.get("secretNames", []),
    }
    if details.get("secretRevision"):
        payload["_secretRevision"] = details["secretRevision"]
    if working:
        prior = db.execute("SELECT build_request FROM deployments WHERE id = %s", (working,)).fetchone()[0] or {}
        if same_configuration(prior, payload) is None:
            payload["_configurationOnly"] = True
    return payload


def same_configuration(prior, payload):
    """True: the existing image already matches. None: only the secrets changed. False: rebuild."""
    if not all(prior.get(key) == payload.get(key) for key in CONFIG_KEYS):
        return False
    return True if prior.get("_secretRevision") == payload.get("_secretRevision") else None


def create_deployment(db, project_id, payload):
    db.execute("""
        INSERT INTO deployments (id, project_id, build_request, build_state)
        VALUES (%s, %s, %s, 'SUBMITTING')
    """, (payload["requestId"], project_id, Jsonb(payload)))
    from preview_sync import enqueue
    enqueue(db, project_id=project_id)
    return UUID(payload["requestId"])


@router.post(build_path, status_code=202)
def deploy(project_id: UUID, identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = owner_portfolio(db, identity)
    _, repo, details, working = lock_project(db, portfolio_id, project_id)
    job = latest(db, project_id)
    if not job or job[3] not in Pending:
        try:
            payload = desired_build(db, portfolio_id, project_id, repo, details, working)
        except ValidationError:
            raise HTTPException(422) from None
        create_deployment(db, project_id, payload)
        # A lost response must be retried with the same request ID and payload.
        db.commit()
        _, _, _, working = lock_project(db, portfolio_id, project_id)
        job = latest(db, project_id)
    return submit_build(db, project_id, job, working)


def ensure_deployment(db, portfolio_id, project_id):
    """Make sure a project has an image matching its current settings, building only if needed.

    Returns (plan, deployment_id):
      REUSED  the current image already matches; deployment_id is that image's deployment
      BUILD   a build was requested, or an identical one is already running
      WAIT    a different build is still running; try again when it finishes
    Raises ValidationError when the project is not a complete live project.
    """
    _, repo, details, working = lock_project(db, portfolio_id, project_id)
    payload = desired_build(db, portfolio_id, project_id, repo, details, working)
    if working:
        prior = db.execute("SELECT build_request FROM deployments WHERE id = %s", (working,)).fetchone()[0] or {}
        if same_configuration(prior, payload) is True:
            return "REUSED", working
    job = latest(db, project_id)
    if job and job[3] in Pending:
        pending = job[1] or {}
        if same_configuration(pending, payload) is True and bool(pending.get("_configurationOnly")) == bool(
                payload.get("_configurationOnly")):
            return "BUILD", job[0]
        return "WAIT", None
    return "BUILD", create_deployment(db, project_id, payload)


def submit_build(db, project_id, job, working):
    if job[3] != "SUBMITTING":
        return result(job, working)

    try:
        payload = job[1]
        if payload.get("_configurationOnly"):
            endpoint = f"/v1/projects/{project_id}/redeploy"
            request = {key: payload[key] for key in ("requestId", "portfolioId", "secretNames")}
        else:
            endpoint = "/v1/deployments"
            request = {key: value for key, value in payload.items() if not key.startswith("_")}
        accepted = Accepted.model_validate(preview_request("POST", endpoint, request))
    except ValidationError:
        raise HTTPException(503) from None
    if accepted.projectId != project_id or accepted.requestId != job[0]:
        raise HTTPException(503)
    # Fetch the full status later, even if the upstream already finished.
    state = accepted.state if accepted.state in Pending else "QUEUED"
    db.execute("UPDATE deployments SET build_job_id = %s, build_state = %s WHERE id = %s",
               (accepted.jobId, state, job[0]))
    return {"state": state, "hasDeployment": bool(working)}


@router.get(build_path)
def deployment_status(project_id: UUID, identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = owner_portfolio(db, identity)
    _, _, _, working = lock_project(db, portfolio_id, project_id)
    job = latest(db, project_id)
    if not job or job[3] not in Pending or not job[2]:
        return result(job, working)

    status = fetch_build_status(portfolio_id, project_id, job[2])
    working = record_build_status(db, project_id, job[0], status, working)
    return {"state": status.state, "hasDeployment": bool(working)}


def fetch_build_status(portfolio_id, project_id, job_id):
    try:
        status = BuildStatus.model_validate(preview_request("GET", f"/v1/deployments/{job_id}"))
    except ValidationError:
        raise HTTPException(503) from None
    if status.jobId != job_id or status.projectId != project_id or status.portfolioId not in (None, portfolio_id):
        raise HTTPException(503)
    return status


def record_build_status(db, project_id, deployment_id, status, working):
    if status.state == "IMAGE_READY":
        if not (status.commitSha and status.commitSha.strip() and status.imageUri and status.imageUri.strip()):
            raise HTTPException(503)
        db.execute("UPDATE deployments SET commit_sha = %s, image_ref = %s WHERE id = %s",
                   (status.commitSha, status.imageUri, deployment_id))
        db.execute("""
            UPDATE projects SET current_deployment_id = %s WHERE id = %s
            AND (current_deployment_id IS NULL OR
                (SELECT created_at FROM deployments WHERE id = current_deployment_id)
                <= (SELECT created_at FROM deployments WHERE id = %s))
        """, (deployment_id, project_id, deployment_id))
        working = db.execute("SELECT current_deployment_id FROM projects WHERE id = %s", (project_id,)).fetchone()[0]
    db.execute("UPDATE deployments SET build_state = %s WHERE id = %s", (status.state, deployment_id))
    if status.state not in Pending:
        from preview_sync import enqueue
        enqueue(db, project_id=project_id)
    return working


_HISTORY_QUERY = """
    SELECT d.id AS "id", d.project_id AS "projectId", p.portfolio_id AS "portfolioId",
           d.build_job_id AS job_id, p.details->>'name' AS name, f.subdomain AS portfolio, d.created_at AS "createdAt",
           d.commit_sha AS commit, COALESCE(d.build_state, CASE WHEN d.has_artifact THEN 'IMAGE_READY' END) AS state,
           COALESCE(p.current_deployment_id = d.id, false) AS current, d.retry_of AS "retryOf"
    FROM deployments d JOIN projects p ON p.id = d.project_id
    JOIN portfolios f ON f.id = p.portfolio_id
"""


@admin_router.get("/deployments")
def deployment_history(db: Database, response: Response, offset: Annotated[int, Query(ge=0)] = 0):
    response.headers["Cache-Control"] = "no-store"
    with db.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(
            _HISTORY_QUERY
            + " ORDER BY d.created_at DESC, d.id DESC LIMIT 26 OFFSET %s", (offset,)
        ).fetchall()

    def display(entry):
        job_id = entry.pop("job_id")
        entry["statusUnavailable"] = False
        if entry["state"] in Pending and job_id:
            try:
                status = fetch_build_status(entry["portfolioId"], entry["projectId"], job_id)
            except HTTPException:
                entry["statusUnavailable"] = True
            else:
                entry["state"] = status.state
        return entry

    db.commit()
    with ThreadPoolExecutor(max_workers=8) as workers:
        items = list(workers.map(display, rows[:25]))
    return {"items": items, "hasMore": len(rows) > 25}


def admin_build(db, deployment_id):
    with db.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute(_HISTORY_QUERY + " WHERE d.id = %s", (deployment_id,)).fetchone()
    if row is None:
        raise HTTPException(404)
    return row


@admin_router.get("/deployments/{deployment_id}")
def admin_deployment(deployment_id: UUID, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    entry = admin_build(db, deployment_id)
    project_id, portfolio_id = entry["projectId"], entry["portfolioId"]
    project = db.execute("""
        SELECT kind, retired, current_deployment_id FROM projects WHERE id = %s FOR UPDATE
    """, (project_id,)).fetchone()
    entry = admin_build(db, deployment_id)
    state, job_id = entry["state"], entry["job_id"]
    last = latest(db, project_id)
    is_latest = last is not None and last[0] == deployment_id
    status_unavailable = False
    failure = None
    if job_id and state in (*Pending, "FAILED"):
        try:
            status = fetch_build_status(portfolio_id, project_id, job_id)
            if state in Pending and is_latest:
                record_build_status(db, project_id, deployment_id, status, project[2])
            if status.state == "FAILED":
                failure = status.safeFailureReason
        except HTTPException:
            status_unavailable = True
        entry = admin_build(db, deployment_id)

    retry = db.execute("SELECT id, build_state FROM deployments WHERE retry_of = %s", (deployment_id,)).fetchone()
    can_retry = project[0] == "live" and not project[1] and entry["state"] == "FAILED" and (
        (is_latest and last[1] is not None)
        or (retry is not None and last and retry[0] == last[0] and retry[1] == "SUBMITTING")
    )
    entry.pop("job_id")
    return entry | {"failureReason": failure, "statusUnavailable": status_unavailable, "canRetry": bool(can_retry)}


@admin_router.post("/deployments/{deployment_id}/retry", status_code=202)
def retry_deployment(deployment_id: UUID, admin: Admin, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    entry = admin_build(db, deployment_id)
    project_id, portfolio_id = entry["projectId"], entry["portfolioId"]
    _, _, _, working = lock_project(db, portfolio_id, project_id)
    job = latest(db, project_id)
    previous_retry = db.execute("SELECT id FROM deployments WHERE retry_of = %s", (deployment_id,)).fetchone()
    if previous_retry:
        retry_id = previous_retry[0]
        # A repeated request returns the original retry and only resumes its
        # submission if it is still the newest build for this project.
        if job and job[0] == retry_id:
            result = submit_build(db, project_id, job, working)
            return {"id": retry_id, "state": result["state"]}
        retry = admin_build(db, retry_id)
        return {"id": retry_id, "state": retry["state"]}

    if not job or job[0] != deployment_id or job[3] != "FAILED" or not job[1]:
        raise HTTPException(409)

    retry_id = uuid4()
    payload = job[1] | {"requestId": str(retry_id), "portfolioDeploymentId": str(retry_id)}
    db.execute("""
        INSERT INTO deployments (id, project_id, build_request, build_state, retry_of,
                                 retry_actor_issuer, retry_actor_subject)
        VALUES (%s, %s, %s, 'SUBMITTING', %s, %s, %s)
    """, (retry_id, project_id, Jsonb(payload), deployment_id, admin.issuer, admin.subject))
    from preview_sync import enqueue
    enqueue(db, project_id=project_id)
    db.commit()
    _, _, _, working = lock_project(db, portfolio_id, project_id)
    job = latest(db, project_id)
    if job[0] != retry_id:
        return {"id": retry_id, "state": admin_build(db, retry_id)["state"]}
    result = submit_build(db, project_id, job, working)
    return {"id": retry_id, "state": result["state"]}
