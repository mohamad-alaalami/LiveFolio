import os

from fastapi import FastAPI

from api_errors import install_error_handlers
from authorization import CognitoTokenVerifier


def create_app(token_verifier: CognitoTokenVerifier | None = None) -> FastAPI:
    app = FastAPI(title="LiveFolio API", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.token_verifier = token_verifier
    install_error_handlers(app)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


def configured_verifier() -> CognitoTokenVerifier | None:
    issuer = os.getenv("COGNITO_ISSUER")
    client_id = os.getenv("COGNITO_CLIENT_ID")
    admin_group = os.getenv("COGNITO_ADMIN_GROUP")
    if issuer is None and client_id is None and admin_group is None:
        return None
    if not issuer or not client_id or not admin_group:
        raise ValueError("Set COGNITO_ISSUER, COGNITO_CLIENT_ID, and COGNITO_ADMIN_GROUP together.")
    return CognitoTokenVerifier(issuer, client_id, admin_group)


app = create_app(configured_verifier())
