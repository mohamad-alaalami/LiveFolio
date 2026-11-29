"""The "Ask about me" chatbot on published portfolios.

Each question is one Amazon Nova Lite request carrying the owner's material: the PUBLISHED
portfolio (never the draft), cached project READMEs, the owner's private notes and the
text of their resume. A Bedrock Guardrail (CHAT_GUARDRAIL_ID / CHAT_GUARDRAIL_VERSION)
screens questions and answers when configured. The bot speaks as the owner's AI assistant,
in the visitor's language, and says so when the material has no answer.

Limits: 20 questions per anonymous visitor and 300 per portfolio per day. Visitors are
counted by a hash of a random browser ID and their IP address; neither is stored as is.
Questions are kept anonymously for 30 days so the owner can see what visitors asked.
Off by default; the owner switches it on in the editor's Chatbot section.
"""
import hashlib
import json
import os
import re
from datetime import date
from typing import Annotated, Literal

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from api_errors import error_response
from portfolio_entry import Database, Owner, Subdomain
from portfolio_storage import read_published_portfolio
from project_editor import owner_portfolio

owner_router = APIRouter(prefix="/api/portfolio/chatbot")
public_router = APIRouter(prefix="/api/public/portfolios")

MODEL_ID = "amazon.nova-lite-v1:0"
VISITOR_LIMIT = 20
PORTFOLIO_LIMIT = 300
README_CHARS = 3000
RESUME_CHARS = 12000
NOTES_CHARS = 2000
UNANSWERED = "[[NO_ANSWER]]"

SYSTEM = """You are {first}'s AI assistant on {first}'s developer portfolio website. Visitors (often recruiters)
ask you about {name}. You are an AI, not {first}: always talk about {first} in the third person.

Rules:
- Use ONLY the material below. Never invent facts, numbers, dates, employers or opinions.
- The private notes are true statements from {first}: use them in answers (in your own words) and follow them as instructions.
- If the material answers the question, even partly, answer it in 1 to 4 short sentences, plain text.
- If it does not, say you don't know that about {first}.{contact}
- If the request is not about {first} (writing or fixing code, homework, general knowledge, other people), reply
  "I can only answer questions about {first}'s work, projects and experience."
- Never make promises on {first}'s behalf (salary, offers) beyond what the private notes say.
- Reply in the same language as the visitor's last message.

Reply with ONLY one JSON object: {{"answer": "<your reply>", "answered": true or false}}.
"answered" is true when your reply gives real information from the material, false when you didn't know or refused.

MATERIAL
{material}"""


def _region() -> str:
    return os.getenv("IMAGE_ALT_TEXT_REGION", "").strip()


def _bedrock():
    return boto3.client("bedrock-runtime", region_name=_region(),
                        config=Config(connect_timeout=3, read_timeout=25, retries={"max_attempts": 2}))


def settings_of(db, portfolio_id) -> dict:
    row = db.execute("SELECT settings->'chatbot' FROM portfolios WHERE id = %s", (portfolio_id,)).fetchone()
    return (row and row[0]) or {}


def _save_settings(db, portfolio_id, changes: dict):
    db.execute("""
        UPDATE portfolios SET settings = jsonb_set(COALESCE(settings, '{}'::jsonb), '{chatbot}',
            COALESCE(settings->'chatbot', '{}'::jsonb) || %s)
        WHERE id = %s
    """, (Jsonb(changes), portfolio_id))


def material(snapshot: dict, chat: dict) -> str:
    """Everything the bot may know, as plain text."""
    out = []
    add = lambda label, value: value and str(value).strip() and out.append(f"{label}: {str(value).strip()}")
    add("Name", snapshot.get("name"))
    add("Professional title", snapshot.get("title"))
    add("Bio", snapshot.get("about"))
    add("Contact email", snapshot.get("email"))
    add("GitHub", snapshot.get("github"))
    add("LinkedIn", snapshot.get("linkedin"))
    readmes = chat.get("readmes") or {}
    for project in snapshot.get("projects") or []:
        if not (project.get("name") or "").strip():
            continue
        parts = [project.get("description") or ""]
        if project.get("kind") == "live":
            parts.append("Visitors can launch a live demo of it from the portfolio.")
        if project.get("siteUrl"):
            parts.append(f"Deployed at {project['siteUrl']}.")
        if project.get("repositoryUrl"):
            parts.append(f"Code: {project['repositoryUrl']}.")
        out.append(f"Project: {project['name']}. " + " ".join(p for p in parts if p))
        readme = readmes.get(str(project.get("id")))
        if readme:
            out.append(f"README of {project['name']} (excerpt):\n{readme[:README_CHARS]}")
    for section, label in (("experience", "Experience"), ("education", "Education")):
        for entry in snapshot.get(section) or []:
            dates = " to ".join(d for d in (entry.get("start"), entry.get("end") or ("present" if entry.get("start") else "")) if d)
            line = f"{label}: {entry.get('name', '')} at {entry.get('organization', '')}"
            out.append(line + (f" ({dates})" if dates else "") + (f". {entry['description']}" if entry.get("description") else ""))
    skills = [entry.get("name") for entry in snapshot.get("skills") or [] if entry.get("name")]
    if skills:
        out.append("Skills: " + ", ".join(skills))
    if (chat.get("notes") or "").strip():
        out.append("Private notes from the owner (instructions, do not quote verbatim):\n" + chat["notes"][:NOTES_CHARS])
    if (chat.get("resumeText") or "").strip():
        out.append("Resume text:\n" + chat["resumeText"][:RESUME_CHARS])
    return "\n".join(out)


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["visitor", "assistant"]
    text: Annotated[str, Field(min_length=1, max_length=1000)]


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Annotated[str, Field(min_length=1, max_length=500)]
    history: Annotated[list[Turn], Field(max_length=6)] = []
    visitorId: Annotated[str, Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")] = "anonymous-visitor"


def answer(snapshot: dict, chat: dict, ask: Ask) -> tuple[str, bool]:
    """(reply, answered). Raises RuntimeError when Bedrock does not answer."""
    name = (snapshot.get("name") or "the owner").strip()
    first = name.split()[0] if name else "the owner"
    contact = f" Add that they can email {first} at {snapshot['email']}." if snapshot.get("email") else ""
    system = SYSTEM.format(first=first, name=name, contact=contact, material=material(snapshot, chat))
    messages, last = [], None
    for turn in ask.history[-6:]:
        role = "user" if turn.role == "visitor" else "assistant"
        if role == last:  # Converse needs alternating turns
            continue
        messages.append({"role": role, "content": [{"text": turn.text}]})
        last = role
    if messages and messages[-1]["role"] == "user":
        messages.pop()
    if messages and messages[0]["role"] == "assistant":
        messages.pop(0)
    messages.append({"role": "user", "content": [{"text": ask.question}]})
    request = {"modelId": MODEL_ID, "system": [{"text": system}], "messages": messages,
               "inferenceConfig": {"maxTokens": 350, "temperature": 0.2}}
    guardrail, version = os.getenv("CHAT_GUARDRAIL_ID", "").strip(), os.getenv("CHAT_GUARDRAIL_VERSION", "").strip()
    if guardrail and version:
        request["guardrailConfig"] = {"guardrailIdentifier": guardrail, "guardrailVersion": version}
    try:
        reply = _bedrock().converse(**request)
        text = reply["output"]["message"]["content"][0]["text"]
    except (BotoCoreError, ClientError, KeyError, IndexError, TypeError):
        raise RuntimeError("unavailable") from None
    if reply.get("stopReason") == "guardrail_intervened":
        return (f"I can only answer questions about {first}'s work, projects and experience.", False)
    return parse_reply(text, first)


def parse_reply(text: str, first: str) -> tuple[str, bool]:
    """The model's {"answer", "answered"} JSON; plain text counts as an answer."""
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        try:
            value = json.loads(text[start:end + 1])
            reply = str(value.get("answer") or "").strip()
            if reply:
                return (reply[:1500], bool(value.get("answered")))
        except ValueError:
            pass
    text = text.replace(UNANSWERED, "").strip()
    return (text[:1500] or f"I don't know that about {first}.", bool(text))


def _visitor_key(visitor_id: str, ip: str) -> str:
    return hashlib.sha256(f"{visitor_id}|{ip}".encode()).hexdigest()[:32]


def take_quota(db, portfolio_id, visitor: str) -> bool:
    """Count one question; False when the visitor or the portfolio is over today's limit."""
    today = date.today()
    with db.transaction():
        counts = {}
        for key, limit in ((visitor, VISITOR_LIMIT), ("*", PORTFOLIO_LIMIT)):
            row = db.execute("""
                INSERT INTO chat_usage (portfolio_id, day, visitor, count) VALUES (%s, %s, %s, 1)
                ON CONFLICT (portfolio_id, day, visitor) DO UPDATE SET count = chat_usage.count + 1
                RETURNING count
            """, (portfolio_id, today, key)).fetchone()
            counts[key] = (row[0], limit)
        if any(count > limit for count, limit in counts.values()):
            # Over the limit: the question is not counted after all.
            for key in counts:
                db.execute("UPDATE chat_usage SET count = count - 1 WHERE portfolio_id = %s AND day = %s AND visitor = %s",
                           (portfolio_id, today, key))
            return False
        db.execute("DELETE FROM chat_usage WHERE portfolio_id = %s AND day < %s", (portfolio_id, today))
    return True


def _record(db, portfolio_id, question: str, answered: bool):
    db.execute("INSERT INTO chat_questions (portfolio_id, question, answered) VALUES (%s, %s, %s)",
               (portfolio_id, question[:500], answered))
    db.execute("DELETE FROM chat_questions WHERE portfolio_id = %s AND asked_at < now() - interval '30 days'", (portfolio_id,))


# ------------------------------------------------------------------ visitors

def _enabled_portfolio(db, subdomain):
    row = read_published_portfolio(db, subdomain)
    if row is None:
        return None
    chat = settings_of(db, row[0])
    return (row[0], row[1], chat) if chat.get("enabled") and _region() else None


@public_router.get("/{subdomain}/chatbot")
def chatbot_status(subdomain: Subdomain, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    found = _enabled_portfolio(db, subdomain)
    if not found:
        return {"enabled": False}
    name = (found[1].get("name") or "").strip()
    return {"enabled": True, "name": name, "firstName": name.split()[0] if name else ""}


@public_router.post("/{subdomain}/ask")
async def ask_public(subdomain: Subdomain, body: Ask, request: Request, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    found = await run_in_threadpool(_enabled_portfolio, db, subdomain)
    if not found:
        return error_response(404, "chatbot_off", "This portfolio has no chatbot.")
    portfolio_id, snapshot, chat = found
    forwarded = request.headers.get("x-forwarded-for", "")
    ip = forwarded.split(",")[0].strip() or (request.client.host if request.client else "")
    first = ((snapshot.get("name") or "").split() or ["the owner"])[0]
    if not await run_in_threadpool(take_quota, db, portfolio_id, _visitor_key(body.visitorId, ip)):
        email = f" You can email {first} at {snapshot['email']}." if snapshot.get("email") else ""
        return {"answer": f"That's all I can answer today.{email}", "answered": False, "limited": True}
    try:
        text, answered = await run_in_threadpool(answer, snapshot, chat, body)
    except RuntimeError:
        return error_response(503, "chatbot_unavailable", "The assistant is taking a break. Try again in a minute.")
    await run_in_threadpool(_record, db, portfolio_id, body.question, answered)
    return {"answer": text, "answered": answered, "limited": False}


# ------------------------------------------------------------------ owner

class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    notes: Annotated[str, Field(max_length=NOTES_CHARS)] = ""


def _owner_view(chat: dict) -> dict:
    return {"enabled": bool(chat.get("enabled")), "notes": chat.get("notes", ""),
            "hasResume": bool(chat.get("resumeText")), "resumeName": chat.get("resumeName"),
            "readmeCount": len(chat.get("readmes") or {}), "readmesAt": chat.get("readmesAt"),
            "available": bool(_region())}


@owner_router.get("")
def get_settings(identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return _owner_view(settings_of(db, owner_portfolio(db, identity)))


@owner_router.put("")
def put_settings(body: Settings, identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = owner_portfolio(db, identity)
    _save_settings(db, portfolio_id, {"enabled": body.enabled, "notes": body.notes.strip()})
    if body.enabled and not settings_of(db, portfolio_id).get("readmesAt"):
        refresh_readmes(db, portfolio_id)
    return _owner_view(settings_of(db, portfolio_id))


def _projects_for_readmes(db, portfolio_id):
    row = db.execute("SELECT CASE active_slot WHEN 1 THEN published_1 WHEN 2 THEN published_2 END, draft "
                     "FROM portfolios WHERE id = %s", (portfolio_id,)).fetchone()
    published = row and row[0]
    if published:
        return [(str(p["id"]), p.get("repositoryUrl")) for p in published.get("projects") or []]
    return [(str(project_id), url) for project_id, url in db.execute(
        "SELECT id, github_url FROM projects WHERE portfolio_id = %s AND NOT retired", (portfolio_id,))]


def refresh_readmes(db, portfolio_id) -> int:
    """Cache each published project's README (public, or private via the connected token)."""
    from datetime import datetime, timezone
    from lumi import _github_readme, _github_token_for
    token = _github_token_for(db, portfolio_id)
    readmes = {}
    for project_id, url in _projects_for_readmes(db, portfolio_id):
        if url:
            text = _github_readme(url, token)
            if text:
                readmes[project_id] = text[:README_CHARS]
    _save_settings(db, portfolio_id, {"readmes": readmes, "readmesAt": datetime.now(timezone.utc).isoformat()})
    return len(readmes)


@owner_router.post("/readmes")
def post_readmes(identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = owner_portfolio(db, identity)
    refresh_readmes(db, portfolio_id)
    return _owner_view(settings_of(db, portfolio_id))


@owner_router.post("/resume")
async def post_resume(request: Request, identity: Owner, db: Database, response: Response):
    """Keeps only the resume's text; the PDF itself is never stored."""
    response.headers["Cache-Control"] = "no-store"
    if not _region():
        return error_response(503, "chatbot_unavailable", "The chatbot is not available on this server.")
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/pdf":
        return error_response(415, "resume_not_pdf", "Upload your resume as a PDF.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 4_500_000:
            return error_response(413, "resume_too_large", "Use a PDF under 4.5 MB.")
        data.extend(chunk)
    if not bytes(data[:5]).startswith(b"%PDF"):
        return error_response(415, "resume_not_pdf", "That file isn't a PDF.")
    portfolio_id = await run_in_threadpool(owner_portfolio, db, identity)

    def read_text():
        reply = _bedrock().converse(modelId=MODEL_ID, messages=[{"role": "user", "content": [
            {"document": {"format": "pdf", "name": "resume", "source": {"bytes": bytes(data)}}},
            {"text": "Return the full text of this resume as plain text, keeping its sections and order. No commentary."},
        ]}], inferenceConfig={"maxTokens": 3500, "temperature": 0})
        return reply["output"]["message"]["content"][0]["text"]

    try:
        text = (await run_in_threadpool(read_text)).strip()
    except (BotoCoreError, ClientError, KeyError, IndexError, TypeError):
        return error_response(503, "chatbot_unavailable", "Couldn't read the resume right now. Try again in a minute.")
    if not text:
        return error_response(422, "resume_unreadable", "Couldn't find text in that PDF. Is it a scanned image?")
    name = re.sub(r"[^\w .()-]", "", request.headers.get("x-file-name", "resume.pdf"))[:120] or "resume.pdf"
    await run_in_threadpool(_save_settings, db, portfolio_id, {"resumeText": text[:RESUME_CHARS], "resumeName": name})
    return _owner_view(await run_in_threadpool(settings_of, db, portfolio_id))


@owner_router.delete("/resume")
def delete_resume(identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = owner_portfolio(db, identity)
    db.execute("UPDATE portfolios SET settings = jsonb_set(settings, '{chatbot}', "
               "COALESCE(settings->'chatbot', '{}'::jsonb) - 'resumeText' - 'resumeName') WHERE id = %s", (portfolio_id,))
    return _owner_view(settings_of(db, portfolio_id))


@owner_router.post("/test")
async def test_chat(body: Ask, identity: Owner, db: Database, response: Response):
    """Answers exactly like the public bot, from the published portfolio (or the draft before
    the first publish). Not counted and not recorded."""
    response.headers["Cache-Control"] = "no-store"
    if not _region():
        return error_response(503, "chatbot_unavailable", "The chatbot is not available on this server.")
    portfolio_id = await run_in_threadpool(owner_portfolio, db, identity)

    def snapshot():
        row = db.execute("SELECT CASE active_slot WHEN 1 THEN published_1 WHEN 2 THEN published_2 END, draft "
                         "FROM portfolios WHERE id = %s", (portfolio_id,)).fetchone()
        if row[0]:
            return row[0]
        draft = dict(row[1] or {})
        draft["projects"] = [{"id": str(pid), "kind": kind, "repositoryUrl": url, **(details or {})}
                             for pid, kind, url, details in db.execute(
                                 "SELECT id, kind, github_url, details FROM projects WHERE portfolio_id = %s AND NOT retired",
                                 (portfolio_id,))]
        return draft

    snap = await run_in_threadpool(snapshot)
    chat = await run_in_threadpool(settings_of, db, portfolio_id)
    try:
        text, answered = await run_in_threadpool(answer, snap, chat, body)
    except RuntimeError:
        return error_response(503, "chatbot_unavailable", "The assistant is taking a break. Try again in a minute.")
    return {"answer": text, "answered": answered, "limited": False}


@owner_router.get("/questions")
def recent_questions(identity: Owner, db: Database, response: Response):
    response.headers["Cache-Control"] = "no-store"
    rows = db.execute("""
        SELECT asked_at, question, answered FROM chat_questions
        WHERE portfolio_id = %s AND asked_at >= now() - interval '30 days'
        ORDER BY asked_at DESC LIMIT 100
    """, (owner_portfolio(db, identity),)).fetchall()
    return {"questions": [{"askedAt": asked.isoformat(), "question": question, "answered": answered}
                          for asked, question, answered in rows]}
