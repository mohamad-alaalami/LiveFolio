"""Resume import: Amazon Nova Lite reads a PDF resume into the portfolio's shape.

Two steps, so nothing changes without the owner's confirmation:
  POST /api/portfolio/resume/read   PDF bytes in, what was found plus what would change out.
  POST /api/portfolio/resume/apply  the found content in; fills ONLY empty profile fields
                                    and adds only entries the portfolio does not have yet.
Nothing the owner wrote is ever replaced. Uses the same Bedrock model, permission and
region (IMAGE_ALT_TEXT_REGION) as alt text and Lumi. The PDF is not stored.
"""
import json
import os
import re
from typing import Annotated

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from api_errors import error_response
from personal_draft import PersonalDraft
from portfolio_entry import Database, Owner
from project_editor import ProjectInput, owner_portfolio
from record_sections import Record, TimelineRecord

router = APIRouter(prefix="/api/portfolio/resume")

MODEL_ID = "amazon.nova-lite-v1:0"
MAX_PDF_BYTES = 4_500_000  # Bedrock's limit for one document in a Converse request
PERSONAL_KEYS = ("name", "title", "about", "email", "github", "linkedin")
PROMPT = """Read this resume and return ONLY one JSON object, no other text, with exactly these keys:
"name": the person's full name,
"title": a short professional title (under 80 characters),
"about": a 2-3 sentence first-person bio based on the resume's summary and experience (under 450 characters),
"email": their email address,
"github": full https GitHub profile URL,
"linkedin": full https LinkedIn profile URL,
"experience": list of {"name": job title, "organization": employer, "start": "YYYY-MM" or null, "end": "YYYY-MM" or null if current, "description": one sentence},
"education": list of {"name": degree and field, "organization": school, "start": "YYYY-MM" or null, "end": "YYYY-MM" or null, "description": one short sentence or ""},
"skills": list of short skill names,
"projects": list of {"name": project name, "description": 1-2 sentences, "repositoryUrl": GitHub repository URL or ""}.
Use "" or [] when something is missing. Copy facts only; never invent anything."""


def _region() -> str:
    return os.getenv("IMAGE_ALT_TEXT_REGION", "").strip()


def _bedrock():
    return boto3.client("bedrock-runtime", region_name=_region(),
                        config=Config(connect_timeout=3, read_timeout=60, retries={"max_attempts": 2}))


class Found(BaseModel):
    """What the resume yielded, already checked against the portfolio's own rules."""
    model_config = ConfigDict(extra="forbid")
    name: str = ""
    title: str = ""
    about: str = ""
    email: str = ""
    github: str = ""
    linkedin: str = ""
    experience: Annotated[list[dict], Field(max_length=50)] = []
    education: Annotated[list[dict], Field(max_length=50)] = []
    skills: Annotated[list[dict], Field(max_length=50)] = []
    projects: Annotated[list[dict], Field(max_length=20)] = []


def _json_object(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object")
    value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("not an object")
    return value


def _text(value, limit: int) -> str:
    return re.sub(r"\s+", " ", value).strip()[:limit] if isinstance(value, str) else ""


def _month(value):
    return value if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{3}-(0[1-9]|1[0-2])", value) else None


def normalize(raw: dict) -> Found:
    """Keep only what passes the same validation as the editor; drop the rest quietly."""
    found = {}
    for key, limit in (("name", 100), ("title", 120), ("about", 500), ("email", 254), ("github", 2048), ("linkedin", 2048)):
        value = _text(raw.get(key), limit)
        try:
            PersonalDraft(**{key: value})
            found[key] = value
        except ValidationError:
            found[key] = ""
    for section in ("experience", "education"):
        entries = []
        for item in raw.get(section) or []:
            if not isinstance(item, dict):
                continue
            start, end = _month(item.get("start")), _month(item.get("end"))
            if end and (not start or end < start):
                end = None
            try:
                entries.append(TimelineRecord(
                    name=_text(item.get("name"), 120), organization=_text(item.get("organization"), 120),
                    start=start, end=end, description=_text(item.get("description"), 1000),
                ).model_dump())
            except ValidationError:
                continue
        found[section] = entries[:50]
    skills, seen = [], set()
    for item in raw.get("skills") or []:
        name = _text(item.get("name") if isinstance(item, dict) else item, 120)
        if name and name.lower() not in seen:
            seen.add(name.lower())
            skills.append(Record(name=name).model_dump())
    found["skills"] = skills[:50]
    projects = []
    for item in raw.get("projects") or []:
        if not isinstance(item, dict):
            continue
        repo = _text(item.get("repositoryUrl"), 2048)
        try:
            project = ProjectInput(name=_text(item.get("name"), 120), description=_text(item.get("description"), 2000),
                                   kind="regular", repositoryUrl=repo if repo.startswith("https://github.com/") else None)
        except ValidationError:
            continue
        projects.append({"name": project.name, "description": project.description,
                         "repositoryUrl": str(project.repositoryUrl) if project.repositoryUrl else ""})
    found["projects"] = projects[:20]
    return Found(**found)


def _key(item: dict) -> tuple:
    return (item.get("name", "").strip().lower(), (item.get("organization") or "").strip().lower())


def plan(db, portfolio_id, found: Found) -> dict:
    """What apply would do: which empty fields it fills and which new entries it adds."""
    draft = db.execute("SELECT draft FROM portfolios WHERE id = %s", (portfolio_id,)).fetchone()[0] or {}
    fill = [key for key in PERSONAL_KEYS if getattr(found, key) and not (draft.get(key) or "").strip()]
    add = {}
    for section in ("experience", "education", "skills"):
        have = {_key(item) for item in draft.get(section) or []}
        add[section] = [item for item in getattr(found, section) if _key(item) not in have]
    have_projects = {(details.get("name") or "").strip().lower() for (details,) in db.execute(
        "SELECT details FROM projects WHERE portfolio_id = %s AND NOT retired", (portfolio_id,))}
    add["projects"] = [item for item in found.projects if item["name"].strip().lower() not in have_projects]
    return {"fill": fill, "add": add}


@router.post("/read")
async def read_resume(request: Request, identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if not _region():
        return error_response(503, "resume_import_disabled", "Resume import is not available on this server.")
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/pdf":
        return error_response(415, "resume_not_pdf", "Upload your resume as a PDF.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_PDF_BYTES:
            return error_response(413, "resume_too_large", "Use a PDF under 4.5 MB.")
        data.extend(chunk)
    if not bytes(data[:5]).startswith(b"%PDF"):
        return error_response(415, "resume_not_pdf", "That file isn't a PDF.")
    portfolio_id = await run_in_threadpool(owner_portfolio, db, identity)

    def ask():
        reply = _bedrock().converse(modelId=MODEL_ID, messages=[{"role": "user", "content": [
            {"document": {"format": "pdf", "name": "resume", "source": {"bytes": bytes(data)}}},
            {"text": PROMPT},
        ]}], inferenceConfig={"maxTokens": 3000, "temperature": 0})
        return reply["output"]["message"]["content"][0]["text"]

    try:
        found = normalize(_json_object(await run_in_threadpool(ask)))
    except (BotoCoreError, ClientError):
        return error_response(503, "resume_unavailable", "Couldn't read the resume right now. Try again in a minute.")
    except (KeyError, IndexError, TypeError, ValueError):
        return error_response(422, "resume_unreadable", "Couldn't make sense of that PDF. Is it a text resume, not a scanned image?")
    return {"found": found.model_dump(), "plan": await run_in_threadpool(plan, db, portfolio_id, found)}


@router.post("/apply")
def apply_resume(body: Found, identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = owner_portfolio(db, identity)
    found = normalize(body.model_dump())  # never trust the client's copy
    with db.transaction():
        db.execute("SELECT id FROM portfolios WHERE id = %s FOR UPDATE", (portfolio_id,))
        steps = plan(db, portfolio_id, found)
        updates = {key: getattr(found, key) for key in steps["fill"]}
        draft = db.execute("SELECT draft FROM portfolios WHERE id = %s", (portfolio_id,)).fetchone()[0] or {}
        for section in ("experience", "education", "skills"):
            if steps["add"][section]:
                updates[section] = ((draft.get(section) or []) + steps["add"][section])[:50]
        if updates:
            db.execute("UPDATE portfolios SET draft = draft || %s WHERE id = %s", (Jsonb(updates), portfolio_id))
        for project in steps["add"]["projects"]:
            db.execute("""
                INSERT INTO projects (portfolio_id, kind, github_url, details) VALUES (%s, 'regular', %s, %s)
            """, (portfolio_id, project["repositoryUrl"] or None,
                  Jsonb({"name": project["name"], "description": project["description"], "screenshotUrl": None, "source": None})))
    return {"filled": steps["fill"], "added": {section: len(items) for section, items in steps["add"].items()}}
