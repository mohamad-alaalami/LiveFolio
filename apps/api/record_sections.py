from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator
from psycopg.types.json import Jsonb

from portfolio_entry import Database, Owner

router = APIRouter(prefix="/api/portfolio")

Section = Literal["education", "experience", "skills"]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Month = Annotated[str, Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Label


class TimelineRecord(Record):
    organization: Label
    start: Month | None = None
    end: Month | None = None
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""

    @model_validator(mode="after")
    def validate_dates(self):
        if self.end and (not self.start or self.end < self.start):
            raise ValueError("The end month requires a start month and cannot come before it.")
        return self


class RecordSections(BaseModel):
    model_config = ConfigDict(extra="forbid")
    education: list[TimelineRecord] = Field(default_factory=list, max_length=50)
    experience: list[TimelineRecord] = Field(default_factory=list, max_length=50)
    skills: list[Record] = Field(default_factory=list, max_length=50)


class SectionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    section: Section
    entries: list[dict] = Field(max_length=50)


@router.get("/records", response_model=RecordSections)
def get_records(identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    row = db.execute(
        """
        SELECT p.draft
        FROM portfolios p JOIN users u ON u.id = p.owner_id
        WHERE u.cognito_issuer = %s AND u.cognito_subject = %s
        """,
        (identity.issuer, identity.subject),
    ).fetchone()
    if row is None:
        raise HTTPException(404)
    return {key: row[0][key] for key in RecordSections.model_fields if key in row[0]}


@router.patch("/records", response_model=RecordSections)
def save_records(body: SectionUpdate, identity: Owner, db: Database, response: Response):
    try:
        section = RecordSections.model_validate({body.section: body.entries})
    except ValidationError:
        raise HTTPException(422) from None
    # Merge one section in RDS PostgreSQL. Concurrent writes to separate sections
    # preserve one another and leave the published slots alone.
    row = db.execute(
        """
        UPDATE portfolios p
        SET draft = jsonb_set(p.draft, ARRAY[%s], %s)
        FROM users u
        WHERE u.id = p.owner_id AND u.cognito_issuer = %s AND u.cognito_subject = %s
        RETURNING p.draft
        """,
        (body.section, Jsonb(section.model_dump(mode="json")[body.section]), identity.issuer, identity.subject),
    ).fetchone()
    if row is None:
        raise HTTPException(404)
    response.headers["Cache-Control"] = "no-store"
    return {key: row[0][key] for key in RecordSections.model_fields if key in row[0]}
