from tempfile import TemporaryFile
import re
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, field_validator, model_validator
from psycopg.types.json import Jsonb

from starlette.concurrency import run_in_threadpool

from portfolio_entry import Database, Owner
from project_video import MAX_VIDEO_BYTES, VIDEO_TYPES, matches_video_type, store_video, video_response

router = APIRouter(prefix="/api/portfolio/projects")
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class LiveSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: Text = Field(max_length=255)
    dockerfilePath: Text = Field(max_length=512)
    containerPort: int = Field(strict=True, ge=1, le=65535)
    healthCheckPath: str = Field(pattern=r"^/[-a-zA-Z0-9_./~]*$", max_length=256)

    @field_validator("healthCheckPath")
    @classmethod
    def validate_health_path(cls, path: str) -> str:
        if path.startswith("//"):
            raise ValueError("Use a health path on the project container.")
        return path

    @field_validator("dockerfilePath")
    @classmethod
    def validate_dockerfile(cls, path: str) -> str:
        if not re.fullmatch(r"[a-zA-Z0-9_./-]+", path) or any(
            part in {"", ".", ".."} for part in path.split("/")
        ):
            raise ValueError("Use a Dockerfile path inside the repository.")
        return path


class ProjectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Text = Field(max_length=120)
    description: str = Field(default="", max_length=2000)
    kind: Literal["regular", "live"]
    repositoryUrl: HttpUrl | None = None
    screenshotUrl: HttpUrl | None = None
    # Where the project already runs (Vercel, Render...): a "Visit site" button. HTTPS only.
    siteUrl: HttpUrl | None = None
    # Shown to visitors beside Launch live demo, so never a real password (the form says so).
    demoUsername: str = Field(default="", max_length=120)
    demoPassword: str = Field(default="", max_length=120)
    source: LiveSource | None = None

    @field_validator("repositoryUrl", "screenshotUrl", "siteUrl")
    @classmethod
    def reject_credentials(cls, url: HttpUrl | None, info):
        if url and (url.username is not None or url.password is not None):
            raise ValueError("Use a link without credentials.")
        if url and info.field_name == "siteUrl" and url.scheme != "https":
            raise ValueError("Use an https:// link.")
        return url

    @model_validator(mode="after")
    def validate_source(self):
        if self.kind == "regular":
            if self.source is not None:
                raise ValueError("Regular projects do not use build settings.")
            return self
        repo = self.repositoryUrl
        if (
            self.source is None or repo is None or repo.scheme != "https"
            or repo.host != "github.com" or repo.port not in (None, 443)
            or repo.query is not None or repo.fragment is not None
            or not re.fullmatch(r"/[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+/?", repo.path or "")
        ):
            raise ValueError("Live projects need a GitHub repository and Dockerfile settings.")
        return self


def project_json(row):
    return {
        **{key: value for key, value in row[3].items() if key not in {
            "videoKey", "videoUrl", "imageKey", "environmentVariables",
            "secretNames", "secretRevision", "secretVersionId",
        }},
        "id": row[0], "kind": row[1], "repositoryUrl": row[2],
        "hasVideo": bool(row[3].get("videoKey")),
        "hasImage": bool(row[3].get("imageKey")),
        "hasDeployment": row[4],
    }


def owner_portfolio(db, identity):
    row = db.execute("""
        SELECT p.id FROM portfolios p JOIN users u ON u.id = p.owner_id
        WHERE u.cognito_issuer = %s AND u.cognito_subject = %s
    """, (identity.issuer, identity.subject)).fetchone()
    if row is None:
        raise HTTPException(404)
    return row[0]


@router.get("")
def list_projects(identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    rows = db.execute("""
        SELECT id, kind, github_url, details, current_deployment_id IS NOT NULL
        FROM projects WHERE portfolio_id = %s AND NOT retired
        ORDER BY id
    """, (owner_portfolio(db, identity),))
    return [project_json(row) for row in rows]


@router.post("", status_code=201)
def add_project(body: ProjectInput, identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    fields = body.model_dump(mode="json", exclude={"kind", "repositoryUrl"})
    row = db.execute("""
        INSERT INTO projects (portfolio_id, kind, github_url, details)
        VALUES (%s, %s, %s, %s)
        RETURNING id, kind, github_url, details, current_deployment_id IS NOT NULL
    """, (
        owner_portfolio(db, identity), body.kind,
        str(body.repositoryUrl) if body.repositoryUrl else None, Jsonb(fields),
    )).fetchone()
    return project_json(row)


@router.put("/{project_id}")
def edit_project(project_id: UUID, body: ProjectInput, identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = owner_portfolio(db, identity)
    fields = body.model_dump(mode="json", exclude={"kind", "repositoryUrl"})
    row = db.execute("""
        UPDATE projects SET kind = %s, github_url = %s, details = details || %s
        WHERE id = %s AND portfolio_id = %s AND NOT retired
          AND (%s = 'live' OR current_deployment_id IS NULL)
        RETURNING id, kind, github_url, details, current_deployment_id IS NOT NULL
    """, (
        body.kind, str(body.repositoryUrl) if body.repositoryUrl else None,
        Jsonb(fields), project_id, portfolio_id, body.kind,
    )).fetchone()
    if row is None:
        exists = db.execute(
            "SELECT 1 FROM projects WHERE id = %s AND portfolio_id = %s AND NOT retired",
            (project_id, portfolio_id),
        ).fetchone()
        raise HTTPException(409 if exists else 404)
    return project_json(row)


@router.delete("/{project_id}", status_code=204, response_class=Response)
def remove_project(project_id: UUID, identity: Owner, db: Database, response: Response):
    # Keep the stable ID and deployment history for previously published snapshots.
    result = db.execute("""
        UPDATE projects SET retired = true WHERE id = %s AND portfolio_id = %s
    """, (project_id, owner_portfolio(db, identity)))
    if result.rowcount == 0:
        raise HTTPException(404)
    from preview_sync import enqueue
    enqueue(db, project_id=project_id)
    response.headers["Cache-Control"] = "no-store"

def project_video_key(db: Database, portfolio_id: UUID, project_id: UUID):
    row = db.execute(
        "SELECT details->>'videoKey' FROM projects WHERE id = %s AND portfolio_id = %s AND NOT retired",
        (project_id, portfolio_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404)
    return row[0]


@router.put("/{project_id}/video")
async def upload_project_video(project_id: UUID, identity: Owner, db: Database, request: Request, response: Response):
    portfolio_id = await run_in_threadpool(owner_portfolio, db, identity)
    await run_in_threadpool(project_video_key, db, portfolio_id, project_id)
    media_type = request.headers.get("content-type", "")
    if media_type not in VIDEO_TYPES:
        raise HTTPException(415)
    size = 0
    with TemporaryFile() as data:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_VIDEO_BYTES:
                raise HTTPException(413)
            await run_in_threadpool(data.write, chunk)
        await run_in_threadpool(data.seek, 0)
        header = await run_in_threadpool(data.read, 16)
        if not matches_video_type(header, media_type):
            raise HTTPException(422)
        await run_in_threadpool(data.seek, 0)
        key = f"project-videos/{portfolio_id}/{project_id}/{uuid4()}.{VIDEO_TYPES[media_type]}"
        await run_in_threadpool(store_video, key, data, media_type)
    result = await run_in_threadpool(
        db.execute,
        """
        UPDATE projects SET details = jsonb_set(details - 'aiVideoJobId', '{videoKey}', %s)
        WHERE id = %s AND portfolio_id = %s AND NOT retired
        """,
        (Jsonb(key), project_id, portfolio_id),
    )
    if not result.rowcount:
        raise HTTPException(404)
    response.headers["Cache-Control"] = "no-store"
    return {"hasVideo": True}


@router.get("/{project_id}/video")
def get_project_video(project_id: UUID, identity: Owner, db: Database, response: Response):
    key = project_video_key(db, owner_portfolio(db, identity), project_id)
    if not key:
        raise HTTPException(404)
    response.headers["Cache-Control"] = "no-store"
    return video_response(key)


@router.delete("/{project_id}/video", status_code=204, response_class=Response)
def remove_project_video(project_id: UUID, identity: Owner, db: Database, response: Response):
    result = db.execute(
        "UPDATE projects SET details = details - 'videoKey' - 'aiVideoJobId' WHERE id = %s AND portfolio_id = %s AND NOT retired",
        (project_id, owner_portfolio(db, identity)),
    )
    if not result.rowcount:
        raise HTTPException(404)
    response.headers["Cache-Control"] = "no-store"
