"""Owner-scoped staging of project secrets; plaintext is sent only to preview API."""
import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError
from psycopg.types.json import Jsonb

from admin import preview_request
from portfolio_entry import Database, Owner
from project_editor import owner_portfolio
from project_variables import Name

router = APIRouter(prefix="/api/portfolio/projects")


class SecretSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: UUID
    values: Annotated[dict[Name, SecretStr], Field(max_length=100)]


class Receipt(BaseModel):
    projectId: UUID
    portfolioId: UUID
    versionId: str = Field(pattern=r"^[a-f0-9]{64}$")
    names: list[Name]


def project_details(db, project_id, portfolio_id, *, lock=False):
    row = db.execute("""
        SELECT details FROM projects
        WHERE id = %s AND portfolio_id = %s AND kind = 'live' AND NOT retired
    """ + (" FOR UPDATE" if lock else ""), (project_id, portfolio_id)).fetchone()
    if row is None:
        raise HTTPException(404)
    return row[0]


@router.get("/{project_id}/secrets")
def get_secret_names(project_id: UUID, identity: Owner, db: Database, response: Response):
    details = project_details(db, project_id, owner_portfolio(db, identity))
    response.headers["Cache-Control"] = "no-store"
    return {"names": details.get("secretNames", [])}


@router.put("/{project_id}/secrets", status_code=204, response_class=Response)
def save_secrets(project_id: UUID, body: SecretSubmission, identity: Owner, db: Database):
    portfolio_id = owner_portfolio(db, identity)
    details = project_details(db, project_id, portfolio_id, lock=True)
    if set(body.values).intersection(details.get("environmentVariables", {})):
        raise HTTPException(422)
    if any(len(value.get_secret_value()) > 4096 for value in body.values.values()):
        raise HTTPException(422)
    values = {name: value.get_secret_value() for name, value in body.values.items()}
    if len(json.dumps(values, separators=(",", ":")).encode()) > 60000:
        raise HTTPException(422)
    # Clearing the selection stages no secrets for the next explicit deploy.
    # Existing AWS versions remain pinned for deployments that still use them.
    revision = str(body.requestId)
    if body.values:
        try:
            receipt = Receipt.model_validate(preview_request("PUT", f"/v1/projects/{project_id}/secrets", {
                "requestId": str(body.requestId), "portfolioId": str(portfolio_id),
                "values": values,
            }))
        except ValidationError:
            raise HTTPException(503) from None
        if (receipt.projectId != project_id or receipt.portfolioId != portfolio_id
                or set(receipt.names) != set(body.values)):
            raise HTTPException(503)
        revision = receipt.versionId
    metadata = {"secretNames": sorted(body.values), "secretRevision": revision}
    if body.values:
        metadata["secretVersionId"] = revision
    db.execute("UPDATE projects SET details = details || %s WHERE id = %s",
               (Jsonb(metadata), project_id))
    from preview_sync import enqueue
    enqueue(db, project_id=project_id)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
