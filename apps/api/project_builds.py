from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, ValidationError
from psycopg.types.json import Jsonb

from admin import preview_request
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


@router.post(build_path, status_code=202)
def deploy(project_id: UUID, identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = owner_portfolio(db, identity)
    _, repo, details, working = lock_project(db, portfolio_id, project_id)
    job = latest(db, project_id)
    if not job or job[3] not in Pending:
        try:
            source = LiveSource.model_validate(details.get("source"))
            project = ProjectInput(name=details.get("name"), kind="live", repositoryUrl=repo, source=source)
        except ValidationError:
            raise HTTPException(422) from None

        request_id = uuid4()
        payload = {
            "version": 1, "requestId": str(request_id),
            # HJ requires a correlation ID. For an explicit one-project build,
            # use this operation ID. The portfolio-wide workflow supplies its own parent ID.
            "portfolioDeploymentId": str(request_id),
            "portfolioId": str(portfolio_id), "projectId": str(project_id),
            "repositoryUrl": str(project.repositoryUrl), **source.model_dump(),
            "environmentVariables": details.get("environmentVariables", {}), "secretNames": [],
        }
        db.execute("""
            INSERT INTO deployments (id, project_id, build_request, build_state)
            VALUES (%s, %s, %s, 'SUBMITTING')
        """, (request_id, project_id, Jsonb(payload)))
        # A lost response must be retried with the same request ID and payload.
        db.commit()
        _, _, _, working = lock_project(db, portfolio_id, project_id)
        job = latest(db, project_id)
    if job[3] != "SUBMITTING":
        return result(job, working)

    try:
        accepted = Accepted.model_validate(preview_request("POST", "/v1/deployments", job[1]))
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

    try:
        status = BuildStatus.model_validate(preview_request("GET", f"/v1/deployments/{job[2]}"))
    except ValidationError:
        raise HTTPException(503) from None
    if status.jobId != job[2] or status.projectId != project_id or status.portfolioId not in (None, portfolio_id):
        raise HTTPException(503)
    if status.state == "IMAGE_READY":
        if not (status.commitSha and status.commitSha.strip() and status.imageUri and status.imageUri.strip()):
            raise HTTPException(503)
        db.execute("UPDATE deployments SET commit_sha = %s, image_ref = %s WHERE id = %s",
                   (status.commitSha, status.imageUri, job[0]))
        db.execute("UPDATE projects SET current_deployment_id = %s WHERE id = %s", (job[0], project_id))
        working = job[0]
    db.execute("UPDATE deployments SET build_state = %s WHERE id = %s", (status.state, job[0]))
    return {"state": status.state, "hasDeployment": bool(working)}
