import os
import asyncio
from contextlib import asynccontextmanager, suppress

from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Response

from admin import router as admin_router
from api_errors import install_error_handlers
from authorization import CognitoTokenVerifier, Identity, authenticated_identity
from database import connect_database
import monitoring  # Registers CloudWatch endpoints on the admin router.
import preview_diagnostics  # Admin-only preview build status and redacted project logs.
from personal_draft import router as personal_draft_router
from portfolio_entry import router as portfolio_entry_router
from image_assets import router as image_assets_router
from github_token import router as github_token_router
from lumi import router as lumi_router
from resume_import import router as resume_import_router
from chatbot import owner_router as chatbot_owner_router, public_router as chatbot_public_router
from project_editor import router as project_editor_router
from demo_video import router as demo_video_router
from project_builds import router as project_builds_router
from project_variables import router as project_variables_router
from project_secrets import router as project_secrets_router
from owner_dashboard import router as owner_dashboard_router
from public_previews import router as public_previews_router
from publication import router as publication_router
from record_sections import router as record_sections_router


def create_app(token_verifier: CognitoTokenVerifier | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app):
        tasks = []
        if os.getenv("PREVIEW_SYNC_ENABLED") == "true":
            from preview_sync import serve
            tasks.append(asyncio.create_task(serve()))
        if os.getenv("PUBLISH_WORKER_ENABLED") == "true":
            from publish_worker import serve as serve_publishing
            tasks.append(asyncio.create_task(serve_publishing()))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title="LiveFolio API", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.token_verifier = token_verifier
    install_error_handlers(app)
    app.include_router(admin_router)
    app.include_router(preview_diagnostics.owner_router)
    app.include_router(portfolio_entry_router)
    app.include_router(public_previews_router)
    app.include_router(owner_dashboard_router)
    app.include_router(publication_router)
    app.include_router(personal_draft_router)
    app.include_router(github_token_router)
    app.include_router(lumi_router)
    app.include_router(resume_import_router)
    app.include_router(chatbot_owner_router)
    app.include_router(chatbot_public_router)
    app.include_router(record_sections_router)
    app.include_router(project_editor_router)
    app.include_router(demo_video_router)
    app.include_router(project_builds_router)
    app.include_router(project_variables_router)
    app.include_router(project_secrets_router)
    app.include_router(image_assets_router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/ready")
    def ready(response: Response) -> dict[str, str]:
        response.headers["Cache-Control"] = "no-store"
        try:
            with connect_database() as db:
                db.execute("SELECT 1")
        except psycopg.Error:
            raise HTTPException(503, headers={"Cache-Control": "no-store"}) from None
        return {"status": "ok"}

    @app.get("/api/session")
    def session(identity: Annotated[Identity, Depends(authenticated_identity)], response: Response):
        response.headers["Cache-Control"] = "no-store"
        return {"subject": identity.subject, "role": "admin" if identity.is_admin else "developer"}

    return app


def configured_verifier() -> CognitoTokenVerifier | None:
    issuer = os.getenv("COGNITO_ISSUER")
    client_id = os.getenv("COGNITO_CLIENT_ID")
    admin_group = os.getenv("COGNITO_ADMIN_GROUP")
    admin_subject = os.getenv("COGNITO_ADMIN_SUBJECT")
    if issuer is None and client_id is None and admin_group is None and admin_subject is None:
        return None
    if not issuer or not client_id or not admin_group or not admin_subject:
        raise ValueError("Set COGNITO_ISSUER, COGNITO_CLIENT_ID, COGNITO_ADMIN_GROUP, and COGNITO_ADMIN_SUBJECT together.")
    return CognitoTokenVerifier(issuer, client_id, admin_group, admin_subject)


app = create_app(configured_verifier())
