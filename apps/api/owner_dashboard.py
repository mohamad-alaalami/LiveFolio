"""Owner-only portfolio activity, with no visitor identifiers or IP addresses."""

from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict

from portfolio_entry import Database, Owner, Subdomain
from project_editor import owner_portfolio
from publication import no_cache, published_portfolio
from public_previews import check_browser

router = APIRouter()


class PageView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: UUID


@router.post("/api/public/portfolios/{subdomain}/views", status_code=204)
def record_page_view(subdomain: Subdomain, body: PageView, request: Request, db: Database, response: Response):
    check_browser(request)
    portfolio_id, _ = published_portfolio(db, subdomain)
    db.execute("""
        INSERT INTO portfolio_page_views (id, portfolio_id) VALUES (%s, %s)
        ON CONFLICT (id) DO NOTHING
    """, (body.requestId, portfolio_id))
    response.headers.update(no_cache)


@router.get("/api/portfolio/dashboard")
def owner_dashboard(identity: Owner, db: Database, response: Response):
    response.headers.update(no_cache)
    portfolio_id = owner_portfolio(db, identity)
    portfolio = db.execute("""
        SELECT subdomain, is_published AND NOT is_disabled
        FROM portfolios WHERE id = %s
    """, (portfolio_id,)).fetchone()
    views = db.execute("""
        SELECT count(*), count(*) FILTER (WHERE viewed_at >= now() - interval '30 days')
        FROM portfolio_page_views WHERE portfolio_id = %s
    """, (portfolio_id,)).fetchone()
    daily = db.execute("""
        SELECT days.day, count(v.id) FROM generate_series(
            (now() AT TIME ZONE 'UTC')::date - 13,
            (now() AT TIME ZONE 'UTC')::date, interval '1 day'
        ) days(day) LEFT JOIN portfolio_page_views v
          ON v.portfolio_id = %s AND v.day = days.day::date
        GROUP BY days.day ORDER BY days.day
    """, (portfolio_id,)).fetchall()
    projects = db.execute("""
        SELECT p.id, p.details->>'name', count(l.request_id)
        FROM projects p LEFT JOIN project_preview_launches l ON l.project_id = p.id
        WHERE p.portfolio_id = %s AND p.kind = 'live'
        GROUP BY p.id, p.details->>'name' ORDER BY p.details->>'name', p.id
    """, (portfolio_id,)).fetchall()
    return {
        "subdomain": portfolio[0], "published": portfolio[1],
        "totalViews": views[0], "viewsLast30Days": views[1],
        "dailyViews": [{"date": day.date().isoformat(), "views": count} for day, count in daily],
        "totalPreviewLaunches": sum(project[2] for project in projects),
        "projects": [{"id": str(project_id), "name": name or "Untitled project", "previewLaunches": count}
                     for project_id, name, count in projects],
    }
