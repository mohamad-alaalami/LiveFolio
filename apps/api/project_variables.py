"""Owner-scoped draft settings for live projects."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from psycopg.types.json import Jsonb

from portfolio_entry import Database, Owner
from project_editor import owner_portfolio

router = APIRouter(prefix="/api/portfolio/projects")
path = "/{project_id}/variables"
Name = Annotated[str, StringConstraints(pattern=r"^[A-Z_][A-Z0-9_]*$", max_length=128)]
Value = Annotated[str, StringConstraints(max_length=4096)]


class ProjectVariables(BaseModel):
    model_config = ConfigDict(extra="forbid")
    environmentVariables: dict[Name, Value] = Field(max_length=100)


@router.get(path, response_model=ProjectVariables)
def get_variables(project_id: UUID, identity: Owner, db: Database, response: Response):
    row = db.execute("""
        SELECT details->'environmentVariables'
        FROM projects WHERE id = %s AND portfolio_id = %s AND kind = 'live' AND NOT retired
    """, (project_id, owner_portfolio(db, identity))).fetchone()
    if row is None:
        raise HTTPException(404)
    response.headers["Cache-Control"] = "no-store"
    return ProjectVariables(environmentVariables=row[0] or {})


@router.put(path, status_code=204, response_class=Response)
def save_variables(project_id: UUID, body: ProjectVariables, identity: Owner, db: Database):
    row = db.execute("""
        SELECT details FROM projects WHERE id = %s AND portfolio_id = %s
        AND kind = 'live' AND NOT retired FOR UPDATE
    """, (project_id, owner_portfolio(db, identity))).fetchone()
    if row is None:
        raise HTTPException(404)
    if set(body.environmentVariables).intersection(row[0].get("secretNames", [])):
        raise HTTPException(422)
    updated = db.execute("""
        UPDATE projects SET details = jsonb_set(details, '{environmentVariables}', %s)
        WHERE id = %s AND portfolio_id = %s AND kind = 'live' AND NOT retired
    """, (Jsonb(body.environmentVariables), project_id, owner_portfolio(db, identity)))
    if not updated.rowcount:
        raise HTTPException(404)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
