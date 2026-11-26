"""Durable backend/preview reconciliation. Work is leased and retried safely."""
import asyncio
import logging
import os
import re
from uuid import NAMESPACE_URL, uuid4, uuid5

import psycopg
from fastapi import HTTPException

from admin import preview_request

logger = logging.getLogger("uvicorn.error")


def enqueue(db, project_id=None, portfolio_id=None):
    if project_id is None and portfolio_id is None:
        raise ValueError("A project or portfolio scope is required")
    db.execute("""
        INSERT INTO preview_sync_jobs(project_id)
        SELECT id FROM projects WHERE (%s::uuid IS NULL OR id = %s)
          AND (%s::uuid IS NULL OR portfolio_id = %s)
        ON CONFLICT(project_id) DO UPDATE SET generation = preview_sync_jobs.generation + 1,
            next_attempt_at = now()
    """, (project_id, project_id, portfolio_id, portfolio_id))


def process_project(db, project_id):
    from project_builds import Pending, fetch_build_status, record_build_status, submit_build
    row = db.execute("SELECT portfolio_id FROM projects WHERE id = %s", (project_id,)).fetchone()
    if row is None:
        return False
    portfolio_id = row[0]
    snapshots = db.execute("SELECT published_1, published_2, active_slot, is_published, is_disabled FROM portfolios WHERE id = %s FOR UPDATE",
                           (portfolio_id,)).fetchone()
    retired, details, working, repo, kind = db.execute("""
        SELECT retired, details, current_deployment_id, github_url, kind FROM projects WHERE id = %s FOR UPDATE
    """, (project_id,)).fetchone()
    pending = db.execute("""
        SELECT id, build_request, build_job_id, build_state FROM deployments
        WHERE project_id = %s AND build_state = ANY(%s) ORDER BY created_at, id
    """, (project_id, list(Pending))).fetchall()
    for job in pending:
        if job[3] == "SUBMITTING":
            submit_build(db, project_id, job, working)
        elif job[2]:
            status = fetch_build_status(portfolio_id, project_id, job[2])
            working = record_build_status(db, project_id, job[0], status, working)
    active = snapshots[snapshots[2] - 1] if snapshots[3] and not snapshots[4] and snapshots[2] in (1, 2) else None
    if not retired and kind == "live" and active and any(
        str(project_id) == entry.get("id") for entry in active.get("projects", []) if isinstance(entry, dict)
    ):
        from project_builds import queue_published_build
        queue_published_build(db, portfolio_id, project_id, repo, details, working)
    still_pending = db.execute("SELECT EXISTS(SELECT 1 FROM deployments WHERE project_id = %s AND build_state = ANY(%s))",
                               (project_id, list(Pending))).fetchone()[0]
    referenced = any(str(project_id) == entry.get("id") for snapshot in snapshots[:2] if snapshot
                     for entry in snapshot.get("projects", []) if isinstance(entry, dict))
    if retired and not referenced and not still_pending:
        try:
            result = preview_request("POST", f"/v1/project-domains/{project_id}/retire", {
                "requestId": str(uuid5(NAMESPACE_URL, f"retire/{project_id}")), "portfolioId": str(portfolio_id)
            }, expected_errors=(404,))
            if not result or result.get("projectId") != str(project_id) or result.get("portfolioId") != str(portfolio_id):
                raise HTTPException(503)
        except HTTPException as error:
            if error.status_code != 404:
                raise
        return False
    keep = {details.get("secretVersionId")}
    for request, in db.execute("""
        SELECT d.build_request FROM deployments d JOIN projects p ON p.id = d.project_id
        WHERE p.id = %s AND (d.id = p.current_deployment_id OR d.build_state = ANY(%s))
    """, (project_id, list(Pending))):
        keep.add((request or {}).get("_secretRevision"))
    versions = sorted(value for value in keep if value and re.fullmatch(r"[a-f0-9]{64}", value))
    if versions:
        try:
            result = preview_request("POST", f"/v1/projects/{project_id}/secrets/retention", {
                "requestId": str(uuid4()), "portfolioId": str(portfolio_id), "keepVersionIds": versions,
            }, expected_errors=(404,))
            if not result or result.get("projectId") != str(project_id) or not set(versions).issubset(result.get("retainedVersionIds", [])):
                raise HTTPException(503)
        except HTTPException as error:
            if error.status_code != 404:
                raise
    return still_pending


def run_once():
    token = uuid4()
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as db:
        with db.transaction():
            rows = db.execute("""
                WITH selected AS (
                    SELECT project_id FROM preview_sync_jobs
                    WHERE next_attempt_at <= now() AND (lease_until IS NULL OR lease_until < now())
                    ORDER BY next_attempt_at FOR UPDATE SKIP LOCKED LIMIT 5
                ) UPDATE preview_sync_jobs j SET lease_token = %s, lease_until = now() + interval '2 minutes'
                  FROM selected s WHERE j.project_id = s.project_id RETURNING j.project_id, j.generation
            """, (token,)).fetchall()
        for project_id, generation in rows:
            try:
                with db.transaction():
                    again = process_project(db, project_id)
                    if not again:
                        db.execute("DELETE FROM preview_sync_jobs WHERE project_id = %s AND generation = %s AND lease_token = %s",
                                   (project_id, generation, token))
                    db.execute("""
                        UPDATE preview_sync_jobs SET lease_token = NULL, lease_until = NULL, attempts = 0,
                            next_attempt_at = CASE WHEN generation = %s THEN now() + interval '15 seconds' ELSE now() END
                        WHERE project_id = %s AND lease_token = %s
                    """, (generation, project_id, token))
            except Exception:
                # Never log request payloads, credentials or exception messages.
                logger.error("preview_sync_retry")
                with db.transaction():
                    db.execute("""
                        UPDATE preview_sync_jobs SET lease_token = NULL, lease_until = NULL, attempts = attempts + 1,
                            next_attempt_at = CASE WHEN generation = %s
                                THEN now() + least(300, power(2, least(attempts + 1, 8))) * interval '1 second' ELSE now() END
                        WHERE project_id = %s AND lease_token = %s
                    """, (generation, project_id, token))


async def serve():
    while True:
        try:
            await asyncio.to_thread(run_once)
        except Exception:
            logger.error("preview_sync_unavailable")
        await asyncio.sleep(5)
