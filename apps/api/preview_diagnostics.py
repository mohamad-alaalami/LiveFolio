"""Admin-only diagnostics for live-project previews: build status plus recent container logs.

CloudWatch stays the source of truth. Nothing here is copied into PostgreSQL or S3: each request
reads a bounded window of one project's own log streams, redacts likely secrets, and returns it.

What an administrator can see is limited three ways:
  * the routes sit on the admin router, so require_admin runs before any code here;
  * the instance role may call logs:FilterLogEvents only on the configured preview task log
    group, and a request names one project's stream prefix ("project/<project id>/");
  * volume is capped (window, lines, line length, total bytes, pages, request rate).

Container output is written by user-supplied code, so redaction is best effort. It is a second
line of defence, not a guarantee that no secret can ever appear.
"""

import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException, Query, Response

from admin import router
from monitoring import monitoring_client
from portfolio_entry import Database, Owner
from project_builds import Pending, fetch_build_status
from project_editor import owner_portfolio

# Developers read the same report for their own projects only (see owner_project_logs).
owner_router = APIRouter(prefix="/api/portfolio/projects")

TASK_LOG_GROUP = "MONITORING_PREVIEW_TASK_LOG_GROUP"
MAX_WINDOW_MINUTES = 180
MAX_LINES = 200
MAX_LINE_CHARS = 400
MAX_TOTAL_CHARS = 40_000
MAX_PAGES = 3
MAX_REQUESTS_PER_MINUTE = 20

_calls: list[float] = []
_calls_lock = threading.Lock()


def allow_request(now=None):
    """A small per-process limit on CloudWatch reads from this page."""
    now = time.monotonic() if now is None else now
    with _calls_lock:
        while _calls and now - _calls[0] > 60:
            _calls.pop(0)
        if len(_calls) >= MAX_REQUESTS_PER_MINUTE:
            return False
        _calls.append(now)
        return True


# ---------------------------------------------------------------- redaction

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_REDACTIONS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*", re.S), "[redacted private key]"),
    (re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA)[A-Z0-9]{16}\b"), "[redacted]"),
    (re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*"), "[redacted token]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{6,}"), r"\1 [redacted]"),
    (re.compile(r"(?i)(://[^/\s:@]+:)[^@\s/]+@"), r"\1[redacted]@"),
    (re.compile(
        r"(?i)([\"']?\b[\w.-]*(?:pass(?:word|wd)?|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|"
        r"credential|authorization|auth|cookie|session[_-]?id|signature|dsn)[\w.-]*[\"']?\s*[:=]\s*)"
        r"(\"[^\"]*\"|'[^']*'|[^\s,;&}\]]+)"), r"\1[redacted]"),
    (re.compile(r"\b[A-Za-z0-9+/_-]{32,}={0,2}"), "[redacted]"),
]


def redact(text):
    text = _ANSI.sub("", str(text))
    text = "".join(ch if ch.isprintable() or ch == "\t" else " " for ch in text)
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    text = " ".join(text.split())
    return text if len(text) <= MAX_LINE_CHARS else text[:MAX_LINE_CHARS] + "…"


def stream_label(name):
    """'project/<id>/preview/<task>' becomes 'preview/<last 8 of task>'; nothing else is shown."""
    parts = name.split("/")
    if len(parts) >= 4:
        return f"{parts[2]}/{parts[3][-8:]}"
    return "stream"


# ------------------------------------------------------------------ routes

BUILD_ROW = """
    SELECT p.id, p.portfolio_id, COALESCE(NULLIF(p.details->>'name', ''), 'Untitled project'), pf.subdomain,
           d.id, d.build_state, d.build_job_id, d.created_at, p.current_deployment_id IS NOT NULL
    FROM projects p
    JOIN portfolios pf ON pf.id = p.portfolio_id
    LEFT JOIN LATERAL (
        SELECT id, build_state, build_job_id, created_at FROM deployments
        WHERE project_id = p.id AND build_state IS NOT NULL ORDER BY created_at DESC LIMIT 1
    ) d ON true
"""


def identity(row):
    return {"projectId": str(row[0]), "name": row[2], "portfolio": row[3]}


@router.get("/monitoring/projects")
def preview_projects(db: Database, response: Response, failed: bool = False):
    response.headers["Cache-Control"] = "no-store"
    where = "p.kind = 'live' AND NOT p.retired AND d.id IS NOT NULL"
    if failed:
        where += " AND d.build_state = 'FAILED'"
    rows = db.execute(f"{BUILD_ROW} WHERE {where} ORDER BY d.created_at DESC LIMIT 25").fetchall()
    return {"items": [identity(row) | {"buildState": row[5], "buildAt": row[7].isoformat(),
                                        "hasWorkingImage": row[8]} for row in rows]}


@router.get("/monitoring/projects/{project_id}/logs")
def preview_project_logs(
    project_id: UUID, db: Database, response: Response,
    minutes: Annotated[int, Query(ge=1, le=MAX_WINDOW_MINUTES)] = 60,
    limit: Annotated[int, Query(ge=1, le=MAX_LINES)] = 100,
):
    response.headers["Cache-Control"] = "no-store"
    row = db.execute(f"{BUILD_ROW} WHERE p.id = %s AND p.kind = 'live'", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(404)
    return project_report(db, row, project_id, minutes, limit)


@owner_router.get("/{project_id}/diagnostics")
def owner_project_logs(
    project_id: UUID, identity: Owner, db: Database, response: Response,
    minutes: Annotated[int, Query(ge=1, le=MAX_WINDOW_MINUTES)] = 60,
    limit: Annotated[int, Query(ge=1, le=MAX_LINES)] = 100,
):
    """A developer's own project: build state, failure reason and container output.

    The portfolio comes from the signed-in identity, never from the request, so another
    developer's project (or an unknown one) answers 404 exactly like a missing project.
    """
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = owner_portfolio(db, identity)
    row = db.execute(f"{BUILD_ROW} WHERE p.id = %s AND p.portfolio_id = %s AND p.kind = 'live' AND NOT p.retired",
                     (project_id, portfolio_id)).fetchone()
    if row is None:
        raise HTTPException(404)
    return project_report(db, row, project_id, minutes, limit)


def project_report(db, row, project_id, minutes, limit):
    build = {"state": row[5], "updatedAt": row[7].isoformat() if row[7] else None, "failureReason": None,
             "hasWorkingImage": row[8]}
    if row[4] and row[6] and row[5] in (*Pending, "FAILED"):
        try:
            build["failureReason"] = redact(fetch_build_status(row[1], row[0], row[6]).safeFailureReason or "") or None
        except HTTPException:
            build["statusUnavailable"] = True
    result = identity(row) | {"build": build, "lines": [], "truncated": False}

    group, region = os.getenv("MONITORING_PREVIEW_TASK_LOG_GROUP"), os.getenv("MONITORING_AWS_REGION")
    if not group or not region:
        return result | {"state": "not_configured"}
    if not allow_request():
        raise HTTPException(429, headers={"Retry-After": "30"})

    end = int(datetime.now(timezone.utc).timestamp() * 1000)
    params = {"logGroupName": group, "logStreamNamePrefix": f"project/{project_id}/",
              "startTime": end - minutes * 60 * 1000, "endTime": end, "limit": limit, "unmask": False}
    lines, total, token = [], 0, None
    try:
        with monitoring_client("logs") as logs:
            for _ in range(MAX_PAGES):
                page = logs.filter_log_events(**params)
                for event in page["events"]:
                    text = redact(event["message"])
                    if not text:
                        continue
                    total += len(text)
                    lines.append({"timestamp": event["timestamp"], "stream": stream_label(event["logStreamName"]),
                                  "message": text})
                token = page.get("nextToken")
                if not token or len(lines) >= limit or total >= MAX_TOTAL_CHARS:
                    break
                params["nextToken"] = token
    except (BotoCoreError, ClientError):
        return result | {"state": "unavailable"}
    lines.sort(key=lambda line: line["timestamp"], reverse=True)
    kept, size = [], 0
    for line in lines[:limit]:
        size += len(line["message"])
        if size > MAX_TOTAL_CHARS:
            break
        kept.append(line)
    return result | {"state": "available", "lines": kept,
                     "truncated": bool(token) or len(kept) < len(lines)}


@owner_router.post("/{project_id}/explain-start")
def explain_start(project_id: UUID, identity: Owner, db: Database, response: Response):
    """Lumi reads the project's recent container output and says why the demo didn't start."""
    response.headers["Cache-Control"] = "no-store"
    portfolio_id = owner_portfolio(db, identity)
    row = db.execute(f"{BUILD_ROW} WHERE p.id = %s AND p.portfolio_id = %s AND p.kind = 'live' AND NOT p.retired",
                     (project_id, portfolio_id)).fetchone()
    if row is None:
        raise HTTPException(404)
    report = project_report(db, row, project_id, 60, MAX_LINES)
    if report.get("state") != "available" or not report["lines"]:
        return {"explanation": None, "reason": "no_logs"}
    details = db.execute("SELECT details FROM projects WHERE id = %s", (project_id,)).fetchone()[0] or {}
    from failure_explainer import explain
    lines = [line["message"] for line in sorted(report["lines"], key=lambda line: line["timestamp"])]
    explanation = explain("start", lines, details.get("source") or {})
    return {"explanation": explanation, "reason": None if explanation else "unavailable"}
