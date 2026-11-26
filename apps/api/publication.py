from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import RedirectResponse

from media_storage import media_response
from personal_draft import PersonalDraft
from portfolio_entry import Database, Owner, Subdomain
from portfolio_storage import publish_draft, read_published_portfolio, rollback_publication
from record_sections import RecordSections

router = APIRouter()
private_path = "/api/portfolio/publication"
public_path = "/api/public/portfolios"
no_cache = {"Cache-Control": "no-store"}
project_fields = ("name", "description", "screenshotUrl")


def owner_row(db, identity, lock=False):
    query = """
        SELECT p.id, p.owner_id, p.subdomain, p.is_published, p.is_disabled, p.draft, p.published_1 IS NOT NULL AND p.published_2 IS NOT NULL
        FROM portfolios p JOIN users u ON u.id = p.owner_id
        WHERE u.cognito_issuer = %s AND u.cognito_subject = %s
    """
    row = db.execute(query + (" FOR UPDATE OF p" if lock else ""),
                     (identity.issuer, identity.subject)).fetchone()
    if row is None:
        raise HTTPException(404)
    return row


@router.get(private_path)
def publication_status(identity: Owner, db: Database, response: Response):
    response.headers.update(no_cache)
    row = owner_row(db, identity)
    published = row[3] and not row[4]
    live_projects = []
    if published:
        selected = read_published_portfolio(db, row[2])
        snapshot = selected[1] if selected else {}
        entries = snapshot.get("projects", [])
        ids = [entry.get("id") for entry in entries if isinstance(entry, dict) and entry.get("id")]
        if ids:
            live_ids = {str(project_id) for project_id, in db.execute("""
                SELECT id FROM projects WHERE portfolio_id = %s AND kind = 'live' AND NOT retired
                  AND id = ANY(%s::uuid[])
            """, (row[0], ids))}
            live_projects = [{"id": entry["id"], "name": entry.get("name", "Live project")}
                             for entry in entries if isinstance(entry, dict) and entry.get("id") in live_ids]
    return {"subdomain": row[2], "published": published, "canRollback": published and row[6],
            "liveProjects": live_projects}


@router.post(private_path)
def publish(identity: Owner, db: Database, response: Response):
    portfolio_id, owner_id, _, _, disabled, draft, _ = owner_row(db, identity, lock=True)
    if disabled:
        raise HTTPException(403)

    # Copy presentation data only. Runtime settings and secret references stay private.
    snapshot = {key: draft[key] for key in (
        *PersonalDraft.model_fields, *RecordSections.model_fields, "portraitKey"
    ) if key in draft}
    snapshot["projects"] = []
    live_projects = []
    for project_id, repository_url, details, kind, working in db.execute("""
        SELECT id, github_url, details, kind, current_deployment_id FROM projects
        WHERE portfolio_id = %s AND NOT retired ORDER BY id FOR UPDATE
    """, (portfolio_id,)):
        snapshot["projects"].append({
            "id": str(project_id), "repositoryUrl": repository_url, "kind": kind,
            **{key: details[key] for key in (*project_fields, "imageKey", "videoKey") if key in details},
        })
        if kind == "live":
            live_projects.append((project_id, repository_url, details, working))

    publish_draft(db, owner_id, portfolio_id, snapshot)
    from project_builds import queue_published_build
    for project_id, repository_url, details, working in live_projects:
        queue_published_build(db, portfolio_id, project_id, repository_url, details, working)
    from preview_sync import enqueue
    enqueue(db, portfolio_id=portfolio_id)
    response.headers.update(no_cache)
    return publication_status(identity, db, response)


@router.post(private_path + "/rollback")
def rollback(identity: Owner, db: Database, response: Response):
    portfolio_id, owner_id, _, _, disabled, _, _ = owner_row(db, identity, lock=True)
    if disabled:
        raise HTTPException(403)
    if not rollback_publication(db, owner_id, portfolio_id):
        raise HTTPException(409, headers=no_cache)
    from preview_sync import enqueue
    enqueue(db, portfolio_id=portfolio_id)
    return publication_status(identity, db, response)


@router.delete(private_path, status_code=204, response_class=Response)
def unpublish(identity: Owner, db: Database):
    portfolio_id = owner_row(db, identity, lock=True)[0]
    db.execute("UPDATE portfolios SET is_published = false WHERE id = %s", (portfolio_id,))
    from preview_sync import enqueue
    enqueue(db, portfolio_id=portfolio_id)
    return Response(status_code=204, headers=no_cache)


def active_snapshot(db, subdomain):
    return published_portfolio(db, subdomain)[1]


def published_portfolio(db, subdomain):
    row = read_published_portfolio(db, subdomain)
    if row is None:
        raise HTTPException(404, headers=no_cache)
    return row


def published_live_projects(db, portfolio_id, snapshot):
    # Only snapshots that explicitly published a project as live can launch it.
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
    # Hijazi’s visitor-session request accepts at most 100 IDs.
    return eligible[:100]


@router.get(public_path + "/{subdomain}")
def public_portfolio(subdomain: Subdomain, db: Database, response: Response):
    response.headers.update(no_cache)
    portfolio_id, snapshot = published_portfolio(db, subdomain)
    eligible = set(published_live_projects(db, portfolio_id, snapshot))
    prefix = f"{public_path}/{subdomain}"
    # Serve media through the current snapshot, never through private draft endpoints.
    content = {key: snapshot[key] for key in (
        *PersonalDraft.model_fields, *RecordSections.model_fields
    ) if key in snapshot}
    if snapshot.get("portraitKey"):
        content["portraitUrl"] = prefix + "/portrait"
    content["projects"] = []
    for project in snapshot.get("projects", []):
        item = {key: project[key] for key in ("id", "kind", "repositoryUrl", *project_fields) if key in project}
        if project["id"] in eligible:
            item["canLaunch"] = True
        media = f"{prefix}/projects/{project['id']}"
        if project.get("imageKey"):
            item["screenshotUrl"] = media + "/image"
        if project.get("videoKey"):
            item["videoUrl"] = media + "/video"
        content["projects"].append(item)
    return content


@router.get(public_path + "/{subdomain}/projects/{project_id}/build")
def public_project_build(subdomain: Subdomain, project_id: UUID, db: Database, response: Response):
    response.headers.update(no_cache)
    portfolio_id, snapshot = published_portfolio(db, subdomain)
    if not any(entry.get("id") == str(project_id) and entry.get("kind") == "live"
               for entry in snapshot.get("projects", []) if isinstance(entry, dict)):
        raise HTTPException(404, headers=no_cache)
    row = db.execute("""
        SELECT d.build_state FROM deployments d
        JOIN projects p ON p.id = d.project_id
        WHERE p.id = %s AND p.portfolio_id = %s
        ORDER BY d.created_at DESC, d.id DESC LIMIT 1
    """, (project_id, portfolio_id)).fetchone()
    return {"state": row[0] if row else None}


def published_media(key, video=False):
    if not key:
        raise HTTPException(404, headers=no_cache)
    types = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp",
             "mp4": "video/mp4", "webm": "video/webm"}
    content_type = types.get(key.rsplit(".", 1)[-1])
    if not content_type:
        raise HTTPException(404, headers=no_cache)
    result = media_response(key, content_type, "PROJECT_VIDEO" if video else "PORTFOLIO_MEDIA")
    return RedirectResponse(result["url"], headers=no_cache) if isinstance(result, dict) else result


@router.get(public_path + "/{subdomain}/portrait")
def public_portrait(subdomain: Subdomain, db: Database):
    return published_media(active_snapshot(db, subdomain).get("portraitKey"))


@router.get(public_path + "/{subdomain}/projects/{project_id}/{kind}")
def public_project_asset(subdomain: Subdomain, project_id: UUID, kind: Literal["image", "video"], db: Database):
    snapshot = active_snapshot(db, subdomain)
    for project in snapshot.get("projects", []):
        if project["id"] == str(project_id):
            return published_media(project.get(kind + "Key"), video=kind == "video")
    raise HTTPException(404, headers=no_cache)
