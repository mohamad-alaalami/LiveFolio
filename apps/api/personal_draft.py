import re
from typing import Annotated
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, HttpUrl, StringConstraints, TypeAdapter, field_validator
from psycopg.types.json import Jsonb

from portfolio_entry import Database, Owner

router = APIRouter(prefix="/api/portfolio")
Link = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)]
http_url = TypeAdapter(HttpUrl)


class PersonalDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    about: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254)] = ""
    website: Link = ""
    github: Link = ""
    linkedin: Link = ""
    template: Literal["classic", "split", "bold", "index", "showcase", "console", "bento"] = "classic"

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        if value and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address.")
        return value

    @field_validator("website", "github", "linkedin")
    @classmethod
    def check_link(cls, value: str) -> str:
        if value:
            url = http_url.validate_python(value)
            if not re.match(r"^https?://", value, re.I) or url.username is not None or url.password is not None:
                raise ValueError("Enter an HTTP or HTTPS link without credentials.")
        return value


@router.get("/draft/personal", response_model=PersonalDraft)
def read_personal_draft(identity: Owner, db: Database, response: Response):
    row = db.execute("""
        SELECT p.draft FROM portfolios p JOIN users u ON p.owner_id = u.id
        WHERE u.cognito_issuer = %s AND u.cognito_subject = %s
    """, (identity.issuer, identity.subject)).fetchone()
    if row is None:
        raise HTTPException(404)
    response.headers["Cache-Control"] = "no-store"
    return {key: row[0][key] for key in PersonalDraft.model_fields if key in row[0]}


@router.patch("/draft/personal", status_code=204, response_class=Response)
def save_personal_draft(body: PersonalDraft, identity: Owner, db: Database):
    # Merge only personal fields into PostgreSQL (RDS in AWS). Other workflows
    # save their own draft fields. Published slots and the active pointer stay separate.
    result = db.execute("""
        UPDATE portfolios p SET draft = p.draft || %s::jsonb
        FROM users u WHERE p.owner_id = u.id
          AND u.cognito_issuer = %s AND u.cognito_subject = %s
    """, (Jsonb(body.model_dump(exclude_unset=True)), identity.issuer, identity.subject))
    if not result.rowcount:
        raise HTTPException(404)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
