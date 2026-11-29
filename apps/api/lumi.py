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
from urllib.parse import quote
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


class LumiUnavailable(Exception):
    """Bedrock did not answer; endpoints turn this into a friendly 503."""


def _invoke(messages: list[dict], max_tokens: int = 320, temperature: float = 0.4) -> str:
    try:
        reply = _bedrock().converse(
            modelId=MODEL_ID, messages=messages,
            inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
        )
        return reply["output"]["message"]["content"][0]["text"]
    except (BotoCoreError, ClientError, KeyError, IndexError, TypeError):
        raise LumiUnavailable() from None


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
    try:
        return await _suggest(body, identity, db, response)
    except LumiUnavailable:
        return error_response(503, "lumi_unavailable", "Lumi is taking a break. Try again in a moment.")


async def _suggest(body: LumiRequest, identity: Owner, db: Database, response: Response):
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


# ----------------------------------------------------------------- demo readiness check

DEMO_LIMITS = """LiveFolio live demos run like this:
- Built from ONE Dockerfile at the chosen commit (no docker-compose), on x86-64 Linux, build limit 15 minutes.
- One container with 0.25 vCPU and 512 MB memory. No database or other service is provided.
- The app must listen on 0.0.0.0 at the "container port" the owner entered; the "health check path" must answer HTTP 200 quickly.
- The filesystem resets on every start, and the demo sleeps after 10 minutes without visitors, so it must start fast.
- Visitors open it inside a frame on the portfolio: it must not forbid framing (X-Frame-Options / frame-ancestors).
- Environment variables and secrets come from the project's settings, never from the repo."""

CHECK_PROMPT = """You are Lumi, checking whether a GitHub repository is ready to run as a LiveFolio live demo.
{limits}

The owner's settings: Dockerfile path "{dockerfile}", container port {port}, health check path "{health}", commit/branch "{revision}".
Already checked by code (do not repeat or contradict, and do not mention ports): {checked}

Rules:
- Report a problem ONLY with clear evidence in the files below. Never mention files that are not shown.
- Never write filler such as "none needed" or "consider ... if needed". If something is fine or unknown, leave it out.
- A missing X-Frame-Options or frame-ancestors header is GOOD (framing is allowed). Only flag a header that forbids framing.
- Static servers such as "serve -s build", nginx, or "next start" are production servers.
- When the app and the owner's settings disagree, the fix is to change the setting in LiveFolio, not the code.
- An item must not appear in both lists.
- Write each "good" item as a short sentence (for example: "The Dockerfile builds the app and serves it with a production server.").
- No guesses: never use "may", "might" or "possibly"; leave uncertain things out.
Reply with ONLY one JSON object: {{"good": [short strings], "fix": [{{"problem": short string, "fix": one concrete action}}]}}.
At most 4 "good" and 4 "fix" items. Look at: Dockerfile sanity, health route, production start, fits 512 MB,
database (should be SQLite or in-memory seeded with realistic sample data at startup), demo login seeding if there is a login,
framing, committed secrets.

{files}"""

INTERESTING = ("README.md", "readme.md", "package.json", "requirements.txt", "pyproject.toml", "Pipfile", "go.mod",
               "Gemfile", "pom.xml", "build.gradle", "composer.json", "docker-compose.yml", "docker-compose.yaml",
               "prisma/schema.prisma", ".env.example", "Procfile")
FILLER = re.compile(r"^(none|n/a|not needed|no action)|if needed|none needed|\b(may|might|possibly)\b", re.I)


def _repo_parts(repository_url: str):
    match = re.match(r"https://github\.com/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?$", repository_url or "")
    return (match.group(1), match.group(2)) if match else None


def _github_get(url: str, token: str | None, raw: bool = False):
    headers = {"Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "livefolio-lumi/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urlopen(Request(url, headers=headers), timeout=8) as response:
            body = response.read()
    except (HTTPError, URLError, TimeoutError, OSError):
        return None
    return body.decode("utf-8", errors="replace") if raw else json.loads(body.decode("utf-8", errors="replace"))


def repo_snapshot(repository_url: str, revision: str, dockerfile: str, token: str | None) -> dict | None:
    """The file list and the files worth reading at one commit, trimmed for the model."""
    parts = _repo_parts(repository_url)
    if not parts:
        return None
    owner, name = parts
    ref = quote(revision, safe="")
    tree = _github_get(f"https://api.github.com/repos/{owner}/{name}/git/trees/{ref}?recursive=1", token)
    if not isinstance(tree, dict) or "tree" not in tree:
        return None
    paths = [item["path"] for item in tree["tree"] if item.get("type") == "blob"]
    wanted = [dockerfile] + [path for path in INTERESTING if path in paths]
    wanted += [path for path in paths
               if re.search(r"(^|/)(seed|seeds|fixtures)[^/]*\.(py|js|ts|sql|json)$|\.(sqlite3?|db)$", path)][:3]
    files = {}
    for path in dict.fromkeys(wanted):
        if path not in paths:
            continue
        if path.endswith((".sqlite", ".sqlite3", ".db")):
            files[path] = "(binary database file present in the repo)"
            continue
        text = _github_get(f"https://api.github.com/repos/{owner}/{name}/contents/{quote(path)}?ref={ref}", token, raw=True)
        if text is not None:
            files[path] = text[:4000]
    return {"paths": paths[:400], "files": files, "dockerfile_found": dockerfile in paths}


def port_check(dockerfile_text: str, port: int) -> dict:
    """The Dockerfile's EXPOSE lines against the owner's container port, decided in code."""
    exposed = sorted({int(number) for line in re.findall(r"(?im)^\s*EXPOSE\s+(.+)$", dockerfile_text)
                      for number in re.findall(r"\d+", line) if 0 < int(number) < 65536})
    if not exposed:
        return {"note": "the Dockerfile has no EXPOSE line."}
    if port in exposed:
        return {"note": f"the Dockerfile exposes {port}, matching the container port.",
                "good": f"Port {port} matches the Dockerfile."}
    shown = ", ".join(map(str, exposed))
    return {"note": f"the Dockerfile exposes {shown}, not the container port {port}.",
            "fix": {"problem": f"Your Dockerfile exposes {shown}, but the project's container port is {port}.",
                    "fix": f"Set Container port to {exposed[0]} in the project settings (or make the app listen on {port})."}}


class RepoCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repositoryUrl: Annotated[str, Field(max_length=300)]
    revision: Annotated[str, Field(min_length=1, max_length=255)]
    dockerfilePath: Annotated[str, Field(min_length=1, max_length=512)] = "Dockerfile"
    containerPort: Annotated[int, Field(ge=1, le=65535)] = 8000
    healthCheckPath: Annotated[str, Field(max_length=256)] = "/"


def _parse_check(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    value = json.loads(text[start:end + 1]) if 0 <= start < end else {}
    good = [_one_line(item, 200) for item in value.get("good", []) if isinstance(item, str) and item.strip()][:5]
    fix = [{"problem": _one_line(item.get("problem", ""), 200), "fix": _one_line(item.get("fix", ""), 300)}
           for item in value.get("fix", []) if isinstance(item, dict) and item.get("problem")
           and not FILLER.search(str(item.get("fix", ""))) and not FILLER.search(str(item.get("problem", "")))][:5]
    if not good and not fix:
        raise ValueError("empty check")
    return {"good": good, "fix": fix}


def merge_port(port: dict, result: dict) -> dict:
    """The code's port verdict always wins: the model's port remarks are dropped."""
    good = [item for item in result["good"] if "port" not in item.lower()]
    fix = [item for item in result["fix"] if "port" not in item["problem"].lower()]
    return {"good": ([port["good"]] if port.get("good") else []) + good[:4],
            "fix": ([port["fix"]] if port.get("fix") else []) + fix[:4]}


@router.post("/check-repo")
async def check_repo(body: RepoCheck, identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if not _region():
        return error_response(503, "lumi_disabled", "Lumi is not configured on this server.")
    portfolio_id = await run_in_threadpool(owner_portfolio, db, identity)
    if not _repo_parts(body.repositoryUrl):
        return error_response(422, "no_repository", "Add a GitHub repository first.")
    token = await run_in_threadpool(_github_token_for, db, portfolio_id)
    snapshot = await run_in_threadpool(repo_snapshot, body.repositoryUrl, body.revision, body.dockerfilePath, token)
    if snapshot is None:
        return error_response(422, "repo_unreadable", "Couldn't read that repository at that branch or commit. "
                              "Check both, and connect GitHub if the repo is private.")
    if not snapshot["dockerfile_found"]:
        return {"good": [], "fix": [{"problem": f"No file at \"{body.dockerfilePath}\" in that commit.",
                                     "fix": "Add a Dockerfile there, or correct the Dockerfile path in the form."}]}
    port = port_check(snapshot["files"].get(body.dockerfilePath, ""), body.containerPort)
    files = "\n\n".join(f"--- {path} ---\n{text}" for path, text in snapshot["files"].items())
    prompt = CHECK_PROMPT.format(limits=DEMO_LIMITS, dockerfile=body.dockerfilePath, port=body.containerPort,
                                 health=body.healthCheckPath, revision=body.revision, checked=port["note"],
                                 files="File list (first 400):\n" + "\n".join(snapshot["paths"]) + "\n\n" + files)
    try:
        reply = await run_in_threadpool(_invoke, [{"role": "user", "content": [{"text": prompt}]}], 900, 0.1)
        result = _parse_check(reply)
    except (LumiUnavailable, ValueError, TypeError, AttributeError):
        if not port.get("fix"):
            return error_response(503, "lumi_unavailable", "Lumi didn't return a usable check. Try again.")
        result = {"good": [], "fix": []}
    return merge_port(port, result)
