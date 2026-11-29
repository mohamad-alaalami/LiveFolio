"""Asynchronous publishing: one Publish action, builds on demand, a static site in S3.

Flow of a 'publish' job (publish_jobs):

  PENDING     the owner's click froze the snapshot. For each live project the worker asks
              project_builds.ensure_deployment: reuse the current image if it still matches
              the project's settings, otherwise request a build through the preview service.
  BUILDING    wait for those builds. Publishing is all-or-nothing: if any project cannot be
              built the job fails after the other builds have finished, so the owner sees every
              failing project with its reason at once. Images that were built stay for reuse.
  PUBLISHING  copy media, replace published/<name>/site.json, invalidate the CDN, flip the
              published slot in PostgreSQL, prune old media. Each step is safe to repeat.
  SUCCEEDED / FAILED  A failed job changes nothing public: the previous version (if any) stays
              live and fully working, and a first publication stays unpublished.

PostgreSQL stays the source of truth. A 'sync' job re-projects the database state to the
static files (rollback, unpublish, admin disable or restore, and the repair after a failed
publish), so the files can never stay different from the database for long.

The worker (publish_worker.py) leases jobs, so several backend processes are safe.
"""

import logging
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import ValidationError

import static_publisher
from personal_draft import PersonalDraft
from portfolio_storage import publish_draft
from project_builds import (
    Pending, ensure_deployment, fetch_build_status, latest, lock_project, record_build_status, submit_build,
)
from record_sections import RecordSections
from site_content import PROJECT_FIELDS, build_site, media_name, snapshot_media_keys

logger = logging.getLogger("uvicorn.error")
Active = ("PENDING", "BUILDING", "PUBLISHING")
MAX_BUILD_MINUTES = 45
MAX_PUBLISH_ATTEMPTS = 8
SYNC_GIVE_UP_HOURS = 24


# ------------------------------------------------------------------ requests

def build_snapshot(db, portfolio_id, draft):
    """Presentation data only. Runtime settings and secret references stay private."""
    snapshot = {key: draft[key] for key in (
        *PersonalDraft.model_fields, *RecordSections.model_fields, "portraitKey"
    ) if key in draft}
    snapshot["projects"] = []
    for project_id, repository_url, details, kind in db.execute("""
        SELECT id, github_url, details, kind FROM projects
        WHERE portfolio_id = %s AND NOT retired ORDER BY id
    """, (portfolio_id,)):
        snapshot["projects"].append({
            "id": str(project_id), "repositoryUrl": repository_url, "kind": kind,
            **{key: details[key] for key in (*PROJECT_FIELDS, "imageKey", "videoKey") if key in details},
        })
    return snapshot


def validate_snapshot(snapshot):
    """Reject a portfolio the public template could not show. Raises 422 with plain messages."""
    problems = []
    try:
        PersonalDraft.model_validate({key: snapshot[key] for key in PersonalDraft.model_fields if key in snapshot})
        RecordSections.model_validate({key: snapshot[key] for key in RecordSections.model_fields if key in snapshot})
    except ValidationError as error:
        problems.extend(f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in error.errors()[:5])
    if problems:
        raise HTTPException(422, detail={"problems": problems})


def start_publish(db, portfolio_id, snapshot):
    """Create the publish job, or return the one already running. Returns the job ID."""
    validate_snapshot(snapshot)
    row = db.execute("""
        INSERT INTO publish_jobs (portfolio_id, action, state, snapshot)
        VALUES (%s, 'publish', 'PENDING', %s)
        ON CONFLICT (portfolio_id, action) WHERE state IN ('PENDING', 'BUILDING', 'PUBLISHING')
        DO UPDATE SET updated_at = publish_jobs.updated_at
        RETURNING id
    """, (portfolio_id, Jsonb(snapshot))).fetchone()
    return row[0]


def enqueue_sync(db, portfolio_id):
    """Ask the worker to re-project the database state to the static files."""
    db.execute("""
        INSERT INTO publish_jobs (portfolio_id, action, state) VALUES (%s, 'sync', 'PENDING')
        ON CONFLICT (portfolio_id, action) WHERE state IN ('PENDING', 'BUILDING', 'PUBLISHING')
        DO UPDATE SET updated_at = clock_timestamp(), next_attempt_at = now()
    """, (portfolio_id,))


def job_status(db, portfolio_id):
    """The newest publish job, with per-project progress, for the owner's screen."""
    job = db.execute("""
        SELECT id, state, failure_code, failure_detail, created_at, finished_at
        FROM publish_jobs WHERE portfolio_id = %s AND action = 'publish'
        ORDER BY created_at DESC LIMIT 1
    """, (portfolio_id,)).fetchone()
    if job is None:
        return None
    projects = [
        {"name": name, "state": state, "reused": plan == "REUSED", "failure": failure}
        for name, plan, state, failure in db.execute("""
            SELECT name, plan, state, failure_detail FROM publish_job_projects
            WHERE job_id = %s ORDER BY name, project_id
        """, (job[0],))
    ]
    return {"id": str(job[0]), "state": job[1], "failureCode": job[2], "failure": job[3],
            "createdAt": job[4].isoformat(), "finishedAt": job[5].isoformat() if job[5] else None,
            "projects": projects}


# ------------------------------------------------------------- eligibility

def published_live_projects(db, portfolio_id, snapshot):
    """IDs of the snapshot's live projects that can be launched: a working image exists
    and it was built from the repository the snapshot names."""
    projects = [project for project in snapshot.get("projects", []) if project.get("kind") == "live"]
    if not projects:
        return []
    candidates = {
        str(project_id): (repository_url, build_request)
        for project_id, repository_url, build_request in db.execute("""
            SELECT p.id, p.github_url, d.build_request
            FROM projects p JOIN deployments d ON d.id = p.current_deployment_id
            WHERE p.portfolio_id = %s AND p.kind = 'live'
        """, (portfolio_id,))
    }
    eligible = []
    for project in projects:
        candidate = candidates.get(project["id"])
        if candidate is None:
            continue
        repository_url, build_request = candidate
        deployed_repo = (build_request or {}).get("repositoryUrl", repository_url)
        if project.get("repositoryUrl") == deployed_repo:
            eligible.append(project["id"])
    # The preview service's visitor-session request accepts at most 100 IDs.
    return eligible[:100]


# ------------------------------------------------------------------ worker

def claim(db, limit=3):
    """Lease due jobs. Returns [(id, action, state)]."""
    token = uuid4()
    with db.transaction():
        rows = db.execute("""
            WITH due AS (
                SELECT id FROM publish_jobs
                WHERE state IN ('PENDING', 'BUILDING', 'PUBLISHING') AND next_attempt_at <= now()
                  AND (lease_until IS NULL OR lease_until < now())
                ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT %s
            ) UPDATE publish_jobs j SET lease_token = %s, lease_until = now() + interval '3 minutes'
              FROM due WHERE j.id = due.id RETURNING j.id, j.action, j.state, j.updated_at
        """, (limit, token)).fetchall()
    return token, rows


def run_once(db):
    token, jobs = claim(db)
    for job_id, action, _, updated_at in jobs:
        try:
            with db.transaction():
                delay = process(db, job_id, action, updated_at)
        except Exception:
            # Never log exception messages: they can contain request data.
            logger.error("publish_retry")
            delay = backoff(db, job_id)
        with db.transaction():
            db.execute("""
                UPDATE publish_jobs SET lease_token = NULL, lease_until = NULL,
                       next_attempt_at = now() + make_interval(secs => %s)
                WHERE id = %s AND lease_token = %s
            """, (delay, job_id, token))
    return len(jobs)


def backoff(db, job_id):
    with db.transaction():
        attempts = db.execute("UPDATE publish_jobs SET attempts = attempts + 1 WHERE id = %s RETURNING attempts",
                              (job_id,)).fetchone()[0]
    return min(300, 2 ** min(attempts, 8))


def process(db, job_id, action, updated_at):
    """Advance one job. Returns seconds until it should run again."""
    row = db.execute("""
        SELECT j.portfolio_id, j.state, j.snapshot, j.slot_flipped, j.created_at, j.attempts,
               p.subdomain, p.owner_id, p.is_published, p.is_disabled, p.active_slot,
               p.published_1, p.published_2, now()
        FROM publish_jobs j JOIN portfolios p ON p.id = j.portfolio_id
        WHERE j.id = %s AND j.state IN ('PENDING', 'BUILDING', 'PUBLISHING') FOR UPDATE OF j
    """, (job_id,)).fetchone()
    if row is None:
        return 5
    if action == "sync":
        return process_sync(db, job_id, row, updated_at)
    return process_publish(db, job_id, row)


def fail(db, job_id, portfolio_id, code, detail):
    db.execute("""
        UPDATE publish_jobs SET state = 'FAILED', failure_code = %s, failure_detail = %s,
               finished_at = now(), updated_at = now() WHERE id = %s
    """, (code, detail, job_id))
    # Whatever happened, make the static files match the database again.
    enqueue_sync(db, portfolio_id)
    return 5


def succeed(db, job_id):
    db.execute("UPDATE publish_jobs SET state = 'SUCCEEDED', finished_at = now(), updated_at = now() "
               "WHERE id = %s", (job_id,))
    return 5


# ---------------------------------------------------------------- publish job

def process_publish(db, job_id, row):
    (portfolio_id, state, snapshot, flipped, created_at, attempts, subdomain, owner_id,
     _, disabled, _, _, _, now) = row
    if disabled:
        return fail(db, job_id, portfolio_id, "DISABLED", "This portfolio is disabled by an administrator.")
    if state == "PENDING":
        return plan_builds(db, job_id, portfolio_id, snapshot)
    if state == "BUILDING":
        if (now - created_at).total_seconds() > MAX_BUILD_MINUTES * 60:
            return fail(db, job_id, portfolio_id, "TIMEOUT", "The builds took too long. Try publishing again.")
        return advance_builds(db, job_id, portfolio_id)
    return finish_publish(db, job_id, portfolio_id, owner_id, subdomain, snapshot, flipped, attempts)


def project_failed(db, job_id, project_id, name, reason, deployment_id=None):
    db.execute("""
        INSERT INTO publish_job_projects (job_id, project_id, name, plan, deployment_id, state, failure_detail)
        VALUES (%s, %s, %s, 'BUILD', %s, 'FAILED', %s)
        ON CONFLICT (job_id, project_id) DO UPDATE SET state = 'FAILED', failure_detail = EXCLUDED.failure_detail
    """, (job_id, project_id, name, deployment_id, clean_reason(reason)))


def clean_reason(text):
    """Bound and de-fang a reason shown to the owner (never to visitors)."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(text or ""))
    return " ".join(text.split())[:300]


def plan_builds(db, job_id, portfolio_id, snapshot):
    invalid = []
    for project in snapshot.get("projects", []):
        if project.get("kind") != "live":
            continue
        name = project.get("name") or "Untitled project"
        try:
            plan, deployment = ensure_deployment(db, portfolio_id, UUID(project["id"]))
        except ValidationError:
            invalid.append((project["id"], name, "It needs a GitHub repository and Dockerfile settings before it can be built."))
            continue
        except HTTPException:
            invalid.append((project["id"], name, "It was changed or removed while publishing."))
            continue
        db.execute("""
            INSERT INTO publish_job_projects (job_id, project_id, name, plan, deployment_id, state)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (job_id, project["id"], name, "REUSED" if plan == "REUSED" else "BUILD", deployment,
              "READY" if plan == "REUSED" else "SUBMITTING"))
    if invalid:
        for project_id, name, reason in invalid:
            project_failed(db, job_id, project_id, name, reason)
        return fail_projects(db, job_id, portfolio_id)
    db.execute("UPDATE publish_jobs SET state = 'BUILDING', updated_at = now() WHERE id = %s", (job_id,))
    return 0


def fail_projects(db, job_id, portfolio_id):
    """Fail the whole job because of project failures, naming each project and its reason."""
    rows = db.execute("SELECT name, failure_detail FROM publish_job_projects WHERE job_id = %s AND state = 'FAILED' "
                      "ORDER BY name", (job_id,)).fetchall()
    detail = " ".join(f"{name}: {reason}" for name, reason in rows)
    count = len(rows)
    summary = (f"{count} live project{'s' if count != 1 else ''} could not be built, so nothing was published. "
               f"Fix {'them' if count != 1 else 'it'} and publish again. ") + detail
    return fail(db, job_id, portfolio_id, "BUILD_FAILED", summary[:1000])


def advance_builds(db, job_id, portfolio_id):
    waiting = False
    for project_id, name, deployment_id, state in db.execute("""
        SELECT project_id, name, deployment_id, state FROM publish_job_projects
        WHERE job_id = %s AND state NOT IN ('READY', 'FAILED') ORDER BY name
    """, (job_id,)).fetchall():
        if deployment_id is None:
            # A different build was still running. Look again.
            try:
                plan, deployment_id = ensure_deployment(db, portfolio_id, project_id)
            except (ValidationError, HTTPException):
                project_failed(db, job_id, project_id, name, "It was changed or removed while publishing.")
                continue
            if deployment_id is None:
                waiting = True
                continue
            db.execute("UPDATE publish_job_projects SET deployment_id = %s, state = %s WHERE job_id = %s AND project_id = %s",
                       (deployment_id, "READY" if plan == "REUSED" else "SUBMITTING", job_id, project_id))
        try:
            build_state, reason = refresh_build(db, portfolio_id, project_id, deployment_id)
        except HTTPException as error:
            if error.status_code in (404, 409):
                project_failed(db, job_id, project_id, name, "It was changed or removed while publishing.",
                               deployment_id)
                continue
            raise  # The preview service is unavailable: try again shortly.
        if build_state == "IMAGE_READY":
            db.execute("UPDATE publish_job_projects SET state = 'READY' WHERE job_id = %s AND project_id = %s",
                       (job_id, project_id))
        elif build_state == "FAILED":
            project_failed(db, job_id, project_id, name,
                           reason or "The build failed. Check the repository and Dockerfile settings.", deployment_id)
        else:
            waiting = True
            db.execute("UPDATE publish_job_projects SET state = %s WHERE job_id = %s AND project_id = %s",
                       (build_state if build_state in ("QUEUED", "VALIDATING", "BUILDING") else "SUBMITTING",
                        job_id, project_id))
    if waiting:
        db.execute("UPDATE publish_jobs SET updated_at = now() WHERE id = %s", (job_id,))
        return 5
    if db.execute("SELECT 1 FROM publish_job_projects WHERE job_id = %s AND state = 'FAILED' LIMIT 1",
                  (job_id,)).fetchone():
        return fail_projects(db, job_id, portfolio_id)
    db.execute("UPDATE publish_jobs SET state = 'PUBLISHING', updated_at = now() WHERE id = %s", (job_id,))
    return 0


def refresh_build(db, portfolio_id, project_id, deployment_id):
    """Submit or poll one deployment. Returns (build state, owner-facing failure reason or None)."""
    _, _, _, working = lock_project(db, portfolio_id, project_id)
    state, job_ref, request = db.execute(
        "SELECT build_state, build_job_id, build_request FROM deployments WHERE id = %s", (deployment_id,)).fetchone()
    if state == "SUBMITTING":
        job = latest(db, project_id)
        if job and job[0] == deployment_id:
            return submit_build(db, project_id, job, working)["state"], None
        return state, None
    if state in Pending and job_ref:
        status = fetch_build_status(portfolio_id, project_id, job_ref)
        record_build_status(db, project_id, deployment_id, status, working)
        reason = getattr(status, "safeFailureReason", None) if status.state == "FAILED" else None
        if status.state == "FAILED":
            # Lumi turns the build log into "why + fix"; any problem keeps the generic reason.
            from failure_explainer import explain_build
            reason = explain_build(getattr(status, "codebuildBuildId", None), request or {}) or reason
        return status.state, reason
    return state, None


def finish_publish(db, job_id, portfolio_id, owner_id, subdomain, snapshot, flipped, attempts):
    launchable = set(published_live_projects(db, portfolio_id, snapshot))
    missing = [project for project in snapshot.get("projects", [])
               if project.get("kind") == "live" and project["id"] not in launchable]
    if missing:
        for project in missing:
            project_failed(db, job_id, project["id"], project.get("name") or "Untitled project",
                           "No working image is available for it.")
        return fail_projects(db, job_id, portfolio_id)
    content, media = build_site(snapshot, subdomain, launchable)
    try:
        for key in media:
            static_publisher.copy_media(subdomain, key)
        if not flipped:
            # Replacing site.json is the moment the new version becomes public.
            static_publisher.write_site(subdomain, content)
            static_publisher.invalidate(subdomain)
    except static_publisher.PublishError as error:
        if attempts + 1 >= MAX_PUBLISH_ATTEMPTS:
            return fail(db, job_id, portfolio_id, "STORAGE", str(error))
        raise
    if not flipped:
        if not publish_draft(db, owner_id, portfolio_id, snapshot):
            return fail(db, job_id, portfolio_id, "DISABLED", "This portfolio is disabled by an administrator.")
        db.execute("UPDATE publish_jobs SET slot_flipped = true WHERE id = %s", (job_id,))
        from preview_sync import enqueue  # retire projects the new version no longer lists
        enqueue(db, portfolio_id=portfolio_id)
    try:
        static_publisher.prune_media(subdomain, prune_keep(db, portfolio_id))
    except static_publisher.PublishError:
        logger.error("publish_prune_deferred")  # Only cost: the next synchronization prunes again.
    db.execute("UPDATE portfolios SET static_job_id = %s WHERE id = %s", (job_id, portfolio_id))
    # The chatbot reads project READMEs; refresh them for the version just published.
    from chatbot import refresh_readmes, settings_of
    if settings_of(db, portfolio_id).get("enabled"):
        try:
            refresh_readmes(db, portfolio_id)
        except Exception:  # never let a README fetch fail a publish
            logger.error("chatbot_readme_refresh_failed")
    return succeed(db, job_id)


def prune_keep(db, portfolio_id):
    first, second = db.execute("SELECT published_1, published_2 FROM portfolios WHERE id = %s",
                               (portfolio_id,)).fetchone()
    return {media_name(key) for snapshot in (first, second) for key in snapshot_media_keys(snapshot)}


# ------------------------------------------------------------------- sync job

def process_sync(db, job_id, row, updated_at):
    (portfolio_id, _, _, _, created_at, attempts, subdomain, _, published, disabled, active, first, second, now) = row
    snapshot = first if active == 1 else second if active == 2 else None
    try:
        if published and not disabled and snapshot:
            launchable = set(published_live_projects(db, portfolio_id, snapshot))
            content, media = build_site(snapshot, subdomain, launchable)
            for key in media:
                static_publisher.copy_media(subdomain, key)
            static_publisher.write_site(subdomain, content)
            static_publisher.invalidate(subdomain)
            static_publisher.prune_media(subdomain, prune_keep(db, portfolio_id))
        else:
            static_publisher.remove_site(subdomain)
            static_publisher.invalidate(subdomain, everything=True)
    except static_publisher.PublishError:
        if (now - created_at).total_seconds() > SYNC_GIVE_UP_HOURS * 3600:
            db.execute("UPDATE publish_jobs SET state = 'FAILED', failure_code = 'STORAGE', "
                       "failure_detail = 'The static site could not be updated.', finished_at = now() WHERE id = %s",
                       (job_id,))
            return 5
        raise
    # A change that arrived while this ran bumped updated_at: run again instead of finishing.
    done = db.execute("""
        UPDATE publish_jobs SET state = 'SUCCEEDED', finished_at = now()
        WHERE id = %s AND updated_at = %s
    """, (job_id, updated_at)).rowcount
    return 5 if done else 0
