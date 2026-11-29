"""Lumi: a field-aware writing helper for the portfolio editor.

One Nova Lite call per suggestion (apps/api/alt_text.py uses the same model and IAM).
The owner's draft and the project's details are read on the server; Lumi can also pull
a project's GitHub README (public via the unauthenticated API, private via the owner's
connected token). Lumi only suggests — nothing is saved until the owner clicks Insert.
"""
import base64
import json
import os
import re
from typing import Annotated, Literal
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from api_errors import error_response
from starlette.concurrency import run_in_threadpool

from portfolio_entry import Database, Owner
from project_editor import owner_portfolio

router = APIRouter(prefix="/api/portfolio/lumi")

MODEL_ID = "amazon.nova-lite-v1:0"
MAX_CHARS = 2000      # the single longest field (project description)
README_CHARS = 8000   # trimmed before sending to Nova Lite

Action = Literal[
    "write_from_readme",
    "polish",
    "shorter",
    "professional",
    "bio_from_notes",
    "headlines",
]

FIELD_LIMITS = {
    "about": 500,
    "project_description": 500,
    "experience_description": 400,
    "education_description": 400,
    "title": 120,
}

PROMPTS: dict[Action, str] = {
    "polish": (
        "Rewrite the {field_name} below in plain, direct English. Keep the author's voice and the"
        " facts. Fix grammar and awkward phrasing. Return only the rewritten text, no quotes, no"
        " prefaces, no commentary. Stay under {limit} characters."
    ),
    "shorter": (
        "Rewrite the {field_name} below in about half the length while keeping the specific"
        " facts. Return only the rewritten text, no quotes or prefaces."
    ),
    "professional": (
        "Rewrite the {field_name} below in a crisper, more professional register. Don't add"
        " achievements that aren't in the original. Return only the rewritten text."
    ),
    "bio_from_notes": (
        "The author wrote these rough notes about themselves. Turn them into a 2–3 sentence first"
        "-person bio for a developer portfolio. Plain, direct, no clichés. Return only the bio."
    ),
    "headlines": (
        "Suggest 3 one-line professional headlines (each under 70 characters) for this developer's"
        " portfolio. Each on its own line, no numbering, no quotes, no commentary. Base them on"
        " the bio and projects below. Avoid clichés like 'passionate' or 'ninja'."
    ),
    "write_from_readme": (
        "Write a 2–3 sentence project description for a developer's portfolio, based on the"
        " README below. Say what the project does and what it's built with. Plain English, no"
        " marketing language, no quotes. Return only the description, under {limit} characters."
    ),
}


def _region() -> str:
    return os.getenv("IMAGE_ALT_TEXT_REGION", "").strip()  # shares the Bedrock region


def _bedrock():
    return boto3.client("bedrock-runtime", region_name=_region(),
                        config=Config(connect_timeout=3, read_timeout=20, retries={"max_attempts": 2}))


class LumiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Action
    field: Literal["about", "project_description", "experience_description",
                   "education_description", "title"]
    current_text: Annotated[str, Field(default="", max_length=MAX_CHARS)] = ""
    project_id: UUID | None = None


class LumiReply(BaseModel):
    text: str = ""
    options: list[str] = []
    note: str | None = None


def _field_name(field: str) -> str:
    return {
        "about": "bio",
        "project_description": "project description",
        "experience_description": "role description",
        "education_description": "study description",
        "title": "professional headline",
    }[field]


def _one_line(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", text or "").strip(" \"'“”")[:limit]


def _clean(text: str, limit: int) -> str:
    """Trim an LLM reply: drop leading quotes or 'Here is the rewritten…' prefaces."""
    text = (text or "").strip().strip("\"'“”").strip()
    text = re.sub(r"^(sure[,!.]?|okay[,!.]?|ok[,!.]?)\s+", "", text, flags=re.I)
    text = re.sub(r"^(here(?:'s| is)(?:\s+(?:the|your|a|an|my))?(?:\s+\w+){0,4}|here are(?:\s+\w+){0,4}|rewritten|revised|polished)\s*[-—:]+\s*", "", text, flags=re.I)
    return text.strip()[:limit]


def _project(db, portfolio_id, project_id):
    row = db.execute("""
        SELECT id, kind, github_url, details FROM projects
        WHERE id = %s AND portfolio_id = %s AND NOT retired
    """, (project_id, portfolio_id)).fetchone()
    if row is None:
        return error_response(404, "project_not_found", "Project not found.")
    return {"id": row[0], "kind": row[1], "repositoryUrl": row[2], "details": row[3]}


def _portfolio_context(db, portfolio_id):
    row = db.execute("SELECT draft FROM portfolios WHERE id = %s", (portfolio_id,)).fetchone()
    draft = (row and row[0]) or {}
    projects = db.execute("""
        SELECT details FROM projects WHERE portfolio_id = %s AND NOT retired
        ORDER BY id LIMIT 6
    """, (portfolio_id,)).fetchall()
    return {
        "name": (draft.get("name") or "").strip(),
        "title": (draft.get("title") or "").strip(),
        "about": (draft.get("about") or "").strip(),
        "projects": [{"name": (details.get("name") or "").strip(), "description": (details.get("description") or "").strip()}
                     for (details,) in projects if (details.get("name") or "").strip()],
    }


def _github_readme(repository_url: str, token: str | None) -> str | None:
    match = re.match(r"https://github\.com/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?$", repository_url or "")
    if not match:
        return None
    headers = {
        "Accept": "application/vnd.github.raw+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "livefolio-lumi/1.0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    url = f"https://api.github.com/repos/{match.group(1)}/{match.group(2)}/readme"
    try:
        with urlopen(Request(url, headers=headers), timeout=8) as response:
            body = response.read()
    except (HTTPError, URLError, TimeoutError, OSError):
        return None
    # The raw media type returns the file bytes directly; if a client somehow gets JSON, decode base64.
    if body.startswith(b"{"):
        try:
            data = json.loads(body.decode("utf-8", errors="replace"))
            body = base64.b64decode(data.get("content", "")) if data.get("encoding") == "base64" else b""
        except (ValueError, TypeError):
            return None
    return body.decode("utf-8", errors="replace")[:README_CHARS] or None


def _invoke(messages: list[dict], max_tokens: int = 320, temperature: float = 0.4) -> str:
    try:
        reply = _bedrock().converse(
            modelId=MODEL_ID, messages=messages,
            inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
        )
        return reply["output"]["message"]["content"][0]["text"]
    except (BotoCoreError, ClientError, KeyError, IndexError, TypeError):
        return error_response(503, "lumi_unavailable", "Lumi is taking a break. Try again in a moment.")


def _github_token_for(db, portfolio_id) -> str | None:
    """Return the owner's PAT if connected, else None. Reads Secrets Manager."""
    row = db.execute("SELECT settings->>'githubSecretName' FROM portfolios WHERE id = %s",
                     (portfolio_id,)).fetchone()
    secret_name = row and row[0]
    if not secret_name:
        return None
    try:
        import boto3 as _boto3
        from botocore.exceptions import BotoCoreError as _BE, ClientError as _CE
        value = _boto3.client("secretsmanager", region_name=_region() or os.getenv("MONITORING_AWS_REGION") or "us-east-1").get_secret_value(SecretId=secret_name)
        return value.get("SecretString")
    except (BotoCoreError, ClientError, Exception):
        return None


@router.post("/suggest")
async def suggest(body: LumiRequest, identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if not _region():
        return error_response(503, "lumi_disabled", "Lumi is not configured on this server.")
    portfolio_id = await run_in_threadpool(owner_portfolio, db, identity)
    limit = FIELD_LIMITS.get(body.field, 500)
    field_name = _field_name(body.field)

    if body.action == "write_from_readme":
        if not body.project_id:
            return error_response(422, "project_required", "Pick a project first.")
        project = await run_in_threadpool(_project, db, portfolio_id, body.project_id)
        repo = project.get("repositoryUrl")
        if not repo:
            return error_response(422, "no_repository", "Add a GitHub repository to this project first.")
        token = await run_in_threadpool(_github_token_for, db, portfolio_id)
        readme = await run_in_threadpool(_github_readme, repo, token)
        if not readme:
            return error_response(422, "readme_not_found", "Couldn't read the README. If the repo is private, connect GitHub first.")
        project_name = (project.get("details") or {}).get("name") or "the project"
        reply = _invoke([{"role": "user", "content": [{"text":
            PROMPTS["write_from_readme"].format(limit=limit)
            + f"\n\nProject name: {project_name}\n\nREADME:\n{readme}"
        }]}], max_tokens=260, temperature=0.3)
        return LumiReply(text=_clean(reply, limit))

    if body.action in ("polish", "shorter", "professional"):
        if not body.current_text.strip():
            return error_response(422, "empty_text", "Write something first and I'll help you polish it.")
        reply = _invoke([{"role": "user", "content": [{"text":
            PROMPTS[body.action].format(field_name=field_name, limit=limit)
            + f"\n\n{field_name.capitalize()}:\n{body.current_text}"
        }]}], max_tokens=320, temperature=0.3)
        return LumiReply(text=_clean(reply, limit))

    if body.action == "bio_from_notes":
        if not body.current_text.strip():
            return error_response(422, "empty_text", "Jot down some notes about yourself first — what you build, what you're good at, who you are.")
        context = await run_in_threadpool(_portfolio_context, db, portfolio_id)
        reply = _invoke([{"role": "user", "content": [{"text":
            PROMPTS["bio_from_notes"]
            + f"\n\nAuthor's notes:\n{body.current_text}"
            + (f"\n\nFor context, their projects: {', '.join(project['name'] for project in context['projects'])}"
               if context["projects"] else "")
        }]}], max_tokens=260, temperature=0.4)
        return LumiReply(text=_clean(reply, limit))

    if body.action == "headlines":
        context = await run_in_threadpool(_portfolio_context, db, portfolio_id)
        if not context["about"] and not context["projects"]:
            return error_response(422, "not_enough_context", "Add a short bio or at least one project first, then I can suggest headlines.")
        project_lines = "\n".join(f"- {project['name']}: {project['description']}" for project in context["projects"]) or "(none yet)"
        reply = _invoke([{"role": "user", "content": [{"text":
            PROMPTS["headlines"]
            + f"\n\nBio:\n{context['about'] or '(none yet)'}"
            + f"\n\nProjects:\n{project_lines}"
        }]}], max_tokens=180, temperature=0.6)
        options = [_one_line(line, limit) for line in reply.splitlines() if _one_line(line, limit)][:3]
        if not options:
            return error_response(503, "lumi_unavailable", "Lumi didn't return a usable answer. Try again.")
        return LumiReply(text=options[0], options=options)

    return error_response(422, "unsupported_action", "Lumi can't do that yet.")
