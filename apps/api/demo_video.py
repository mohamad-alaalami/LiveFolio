"""Owner-only review, quotas and acceptance of private demo recordings."""
import hashlib
import json
import os
import re
from tempfile import TemporaryFile
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb

from admin import preview_request
from portfolio_entry import Database, Owner
from project_editor import owner_portfolio
from project_video import MAX_VIDEO_BYTES, matches_video_type, store_video
from public_previews import deployment_bindings

router = APIRouter(prefix="/api/projects/{project_id}/ai-video")
TERMINAL = {"READY", "FAILED", "DISCARDED", "ACCEPTED"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def project(db, identity, project_id, response):
    response.headers["Cache-Control"] = "no-store"
    portfolio = owner_portfolio(db, identity)
    row = db.execute("SELECT kind, details, github_url FROM projects WHERE id=%s AND portfolio_id=%s AND NOT retired",
                     (project_id, portfolio)).fetchone()
    if not row or row[0] != "live":
        raise HTTPException(404, "Choose a live project.")
    return portfolio, row[1], row[2]


def eligibility(db, portfolio, project_id):
    row = db.execute("""SELECT subdomain, draft, CASE active_slot WHEN 1 THEN published_1 ELSE published_2 END,
        is_published AND NOT is_disabled FROM portfolios WHERE id=%s""", (portfolio,)).fetchone()
    if not row[3] or not any(str(p.get("id")) == str(project_id) and p.get("kind") == "live" for p in (row[2] or {}).get("projects", [])):
        raise HTTPException(409, "Publish this live project first.")
    binding = deployment_bindings(db, portfolio, [project_id])[str(project_id)]
    policy = preview_request("GET", "/v1/runtime-policy")
    if policy.get("activationMode") == "DISABLED":
        raise HTTPException(409, "Live demos are disabled right now.")
    return binding, row


def login_of(details):
    return {"username": details.get("demoUsername", ""), "password": details.get("demoPassword", "")}


def reject_login(value, details):
    text = json.dumps(value, ensure_ascii=False).casefold()
    if any(secret and secret.casefold() in text for secret in login_of(details).values()):
        raise HTTPException(422, "Remove the demo login from the video text.")


def counts(db, portfolio, project_id):
    # Reserve available finished slots for running films, including jobs from yesterday.
    row = db.execute("""SELECT
        count(*) FILTER (WHERE project_id=%s AND kind='film' AND produced AND created_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'),
        count(*) FILTER (WHERE kind='film' AND produced AND created_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'),
        count(*) FILTER (WHERE project_id=%s AND kind='film' AND created_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'),
        count(*) FILTER (WHERE project_id=%s AND kind='plan' AND created_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'),
        count(*) FILTER (WHERE project_id=%s AND kind='film' AND state NOT IN ('READY','FAILED','DISCARDED','ACCEPTED')),
        count(*) FILTER (WHERE kind='film' AND state NOT IN ('READY','FAILED','DISCARDED','ACCEPTED'))
        FROM demo_video_jobs WHERE portfolio_id=%s""", (project_id, project_id, project_id, project_id, portfolio)).fetchone()
    return {"projectRemaining": max(0, 3-row[0]-row[4]), "accountRemaining": max(0, 10-row[1]-row[5]),
            "runsRemaining": max(0, 6-row[2]), "plansRemaining": max(0, 10-row[3])}


def own_job(db, portfolio, project_id, job_id):
    row = db.execute("SELECT kind,state,preview_job_id,plan,language FROM demo_video_jobs WHERE id=%s AND portfolio_id=%s AND project_id=%s",
        (job_id, portfolio, project_id)).fetchone()
    if not row:
        raise HTTPException(404, "Video job not found.")
    return row


def reconcile(db, portfolio):
    rows = db.execute("SELECT id,preview_job_id,kind FROM demo_video_jobs WHERE portfolio_id=%s AND state NOT IN ('FAILED','DISCARDED','ACCEPTED','READY')", (portfolio,)).fetchall()
    for job, remote, kind in rows:
        if remote:
            reply = preview_request("GET", f"/v1/demo-videos/{remote}")
            db.execute("UPDATE demo_video_jobs SET state=%s, produced=produced OR %s WHERE id=%s",
                (reply["state"], kind == "film" and reply["state"] == "READY", job))


def cards(details, portfolio_row):
    subdomain, draft = portfolio_row[:2]
    draft = draft or {}
    accents = {"index": "#2443d6", "showcase": "#16171a", "console": "#5ee08a", "bento": "#c6f24e", "bold": "#f26b39"}
    address = (os.getenv("DEMO_VIDEO_PORTFOLIO_URL") or "https://{subdomain}.livefolio.site/").replace("{subdomain}", subdomain)
    return ({"projectName": details.get("name", "Demo"), "ownerName": draft.get("name", ""),
             "accent": accents.get(draft.get("template"), "#2563eb"), "narration": "Demo"},
            {"address": address, "line": "Launch the live demo on my portfolio", "narration": "Explore the live demo."})


@router.get("/limits")
def limits(project_id: UUID, identity: Owner, db: Database, response: Response):
    portfolio, details, _ = project(db, identity, project_id, response)
    reason = ""
    config = {"languages": []}
    intro = outro = None
    try:
        _, row = eligibility(db, portfolio, project_id)
        intro, outro = cards(details, row)
        config = preview_request("GET", "/v1/demo-videos/configuration")
        reconcile(db, portfolio)
    except HTTPException as error:
        reason = error.detail if isinstance(error.detail, str) and error.status_code == 409 else "AI demo videos are not available right now."
    return {**counts(db, portfolio, project_id), **config, "reason": reason, "intro": intro, "outro": outro,
            "hasAiVideo": bool(details.get("aiVideoJobId"))}


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: UUID
    language: str = Field(default="en-US", max_length=10)


class Film(Draft):
    planJobId: UUID
    plan: dict


def validated_edits(plan, original, details, language):
    if set(plan) != {"language", "steps"} or plan.get("language") != language:
        raise HTTPException(422, "Keep the plan's language.")
    steps = plan.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= 6:
        raise HTTPException(422, "Keep one to six steps.")
    available = list(original["steps"])
    for step in steps:
        if not isinstance(step, dict) or set(step) - {"action", "target", "path", "value", "narration"}:
            raise HTTPException(422, "Use the drafted actions.")
        match = next((s for s in available if all(s.get(k) == step.get(k) for k in ("action", "target", "path"))), None)
        if match is None:
            raise HTTPException(422, "Use the drafted actions.")
        available.remove(match)
        if not isinstance(step.get("narration"), str) or not 1 <= len(step["narration"].strip()) <= 500:
            raise HTTPException(422, "Add a short narration for each step.")
        if step.get("action") == "type" and (not isinstance(step.get("value"), str) or len(step["value"]) > 200):
            raise HTTPException(422, "Enter a short sample value.")
    reject_login(plan, details)
    if 5 + sum(len(s["narration"].split())/2.5 + .5 for s in steps) > 60:
        raise HTTPException(422, "Shorten the narration to fit one minute.")
    return plan


def start(project_id, body, identity, db, response, kind):
    portfolio, details, repo = project(db, identity, project_id, response)
    binding, row = eligibility(db, portfolio, project_id)
    # All account quota decisions serialize on the owner, even across projects.
    db.execute("SELECT u.id FROM users u JOIN portfolios p ON p.owner_id=u.id WHERE p.id=%s FOR UPDATE OF u", (portfolio,)).fetchone()
    job = uuid5(NAMESPACE_URL, f"{portfolio}/{project_id}/{kind}/{body.requestId}")
    fingerprint = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
    prior = db.execute("SELECT fingerprint FROM demo_video_jobs WHERE id=%s", (job,)).fetchone()
    if prior:
        if prior[0] != fingerprint:
            raise HTTPException(409, "Use a new request for a changed plan.")
        return {"jobId": str(job)}
    reconcile(db, portfolio)
    remaining = counts(db, portfolio, project_id)
    if (kind == "plan" and not remaining["plansRemaining"]) or (kind == "film" and any(not remaining[k] for k in ("projectRemaining", "accountRemaining", "runsRemaining"))):
        raise HTTPException(429, "You've reached today's limit. Try again tomorrow.")
    payload = {"requestId": str(job), "portfolioId": str(portfolio), "projectId": str(project_id),
               "deploymentJobId": binding, "language": body.language, "login": login_of(details)}
    plan = None
    if kind == "plan":
        from lumi import _github_readme, _github_token_for
        payload.update(projectName=details.get("name", ""), description=details.get("description", ""),
            readme=(_github_readme(repo, _github_token_for(db, portfolio)) if repo else "") or "")
        payload["readme"] = payload["readme"][:6000]
        # Source material can mention demo credentials; remove before the model sees it.
        for field in ("readme", "description", "projectName"):
            for secret in payload["login"].values():
                if secret:
                    payload[field] = re.sub(re.escape(secret), "[hidden]", payload[field], flags=re.IGNORECASE)
    else:
        source_job = own_job(db, portfolio, project_id, body.planJobId)
        if source_job[0] != "plan" or not source_job[3]:
            raise HTTPException(409, "Draft and review a plan first.")
        plan = validated_edits(body.plan, source_job[3], details, body.language)
        intro, outro = cards(details, row)
        reject_login([intro, outro], details)
        payload.update(plan=plan, intro=intro, outro=outro)
    remote = preview_request("POST", f"/v1/demo-videos/{'plans' if kind == 'plan' else 'films'}", payload)
    db.execute("""INSERT INTO demo_video_jobs(id,portfolio_id,project_id,kind,state,language,plan,preview_job_id,fingerprint)
        VALUES (%s,%s,%s,%s,'RUNNING',%s,%s,%s,%s)""",
        (job, portfolio, project_id, kind, body.language, Jsonb(plan), remote["jobId"], fingerprint))
    return {"jobId": str(job)}


@router.post("/plan")
def draft(project_id: UUID, body: Draft, identity: Owner, db: Database, response: Response):
    return start(project_id, body, identity, db, response, "plan")


@router.post("/film")
def film(project_id: UUID, body: Film, identity: Owner, db: Database, response: Response):
    return start(project_id, body, identity, db, response, "film")


@router.get("/{job_id}")
def status(project_id: UUID, job_id: UUID, identity: Owner, db: Database, response: Response):
    portfolio, details, _ = project(db, identity, project_id, response)
    row = own_job(db, portfolio, project_id, job_id)
    if row[1] in {"DISCARDED", "ACCEPTED"}:
        return {"state": row[1], "kind": row[0]}
    reply = preview_request("GET", f"/v1/demo-videos/{row[2]}")
    if reply.get("plan"):
        reject_login(reply["plan"], details)
    db.execute("UPDATE demo_video_jobs SET state=%s,produced=produced OR %s,plan=COALESCE(%s,plan) WHERE id=%s",
        (reply["state"], row[0] == "film" and reply["state"] == "READY", Jsonb(reply["plan"]) if reply.get("plan") else None, job_id))
    return reply


class Accept(BaseModel):
    replace: bool = False


@router.post("/{job_id}/accept")
def accept(project_id: UUID, job_id: UUID, body: Accept, identity: Owner, db: Database, response: Response):
    portfolio, details, _ = project(db, identity, project_id, response)
    details = db.execute("SELECT details FROM projects WHERE id=%s FOR UPDATE", (project_id,)).fetchone()[0]
    row = own_job(db, portfolio, project_id, job_id)
    if row[1] == "ACCEPTED":
        return {"hasVideo": True, "aiVideoJobId": str(job_id)}
    if row[0] != "film" or row[1] == "DISCARDED":
        raise HTTPException(409, "Choose a finished video.")
    if details.get("videoKey") and not body.replace:
        raise HTTPException(409, "Confirm replacing your current demo video.")
    reply = preview_request("GET", f"/v1/demo-videos/{row[2]}")
    if reply.get("state") != "READY":
        raise HTTPException(409, "The video is not ready yet.")
    url = reply["result"]["videoUrl"]
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not re.fullmatch(r"[a-z0-9.-]+\.s3(?:\.us-east-1)?\.amazonaws\.com", parsed.netloc):
        raise HTTPException(503, "Could not retrieve this video.")
    video_key = f"project-videos/{portfolio}/{project_id}/{job_id}.mp4"
    with TemporaryFile() as file:
        size = 0
        with build_opener(NoRedirect).open(url, timeout=60) as download:
            if download.status != 200:
                raise HTTPException(503, "Could not retrieve this video.")
            while chunk := download.read(65536):
                size += len(chunk)
                if size > MAX_VIDEO_BYTES:
                    raise HTTPException(413, "This video is too large.")
                file.write(chunk)
        file.seek(0)
        if not matches_video_type(file.read(32), "video/mp4"):
            raise HTTPException(422, "This recording is not a valid MP4.")
        file.seek(0)
        store_video(video_key, file, "video/mp4")
    db.execute("UPDATE projects SET details=details || %s WHERE id=%s", (Jsonb({"videoKey": video_key, "aiVideoJobId": str(job_id)}), project_id))
    db.execute("UPDATE demo_video_jobs SET state='ACCEPTED',produced=true WHERE id=%s", (job_id,))
    # Persist acceptance first so a cleanup retry cannot lose the owner's video.
    db.commit()
    preview_request("DELETE", f"/v1/demo-videos/{row[2]}")
    return {"hasVideo": True, "aiVideoJobId": str(job_id)}


@router.delete("/{job_id}", status_code=204)
def discard(project_id: UUID, job_id: UUID, identity: Owner, db: Database, response: Response):
    portfolio, _, _ = project(db, identity, project_id, response)
    row = own_job(db, portfolio, project_id, job_id)
    if row[1] == "ACCEPTED":
        return
    if row[1] != "DISCARDED":
        reply = preview_request("GET", f"/v1/demo-videos/{row[2]}")
        db.execute("UPDATE demo_video_jobs SET produced=produced OR %s WHERE id=%s", (row[0] == "film" and reply["state"] == "READY", job_id))
        preview_request("DELETE", f"/v1/demo-videos/{row[2]}")
        db.execute("UPDATE demo_video_jobs SET state='DISCARDED' WHERE id=%s", (job_id,))
