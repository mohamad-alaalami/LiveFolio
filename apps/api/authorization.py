"""Cognito access token verification and server-side authorization helpers."""

from dataclasses import dataclass
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import PyJWKClientError, PyJWKError, PyJWTError
from psycopg import Connection

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Identity:
    issuer: str
    subject: str
    is_admin: bool


class CognitoTokenVerifier:
    def __init__(self, issuer: str, client_id: str, admin_group: str, admin_subject: str):
        parsed = urlsplit(issuer)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.query
            or parsed.fragment
            or not client_id.strip()
            or not admin_group.strip()
            or not admin_subject.strip()
        ):
            raise ValueError("Configure an HTTPS issuer, app client ID, and admin group.")
        self.issuer = issuer.rstrip("/")
        self.client_id = client_id
        self.admin_group = admin_group
        self.admin_subject = admin_subject
        self.keys = jwt.PyJWKClient(f"{self.issuer}/.well-known/jwks.json", timeout=3)

    def verify(self, token: str) -> Identity:
        try:
            header = jwt.get_unverified_header(token)
            key_id = header.get("kid")
            if header.get("alg") != "RS256" or not isinstance(key_id, str) or not key_id:
                raise jwt.InvalidTokenError
        except (PyJWTError, TypeError, OverflowError):
            raise unauthorized() from None

        try:
            # Use the cached key set. An arbitrary key ID must not trigger a refresh.
            keys = self.keys.get_signing_keys()
        except (PyJWKClientError, PyJWKError, ValueError):
            raise HTTPException(503) from None

        key = next((key for key in keys if key.key_id == key_id and key.algorithm_name == "RS256"), None)
        if key is None:
            raise unauthorized()
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                issuer=self.issuer,
                leeway=30,
                options={
                    "require": ["iss", "sub", "iat", "exp", "token_use", "client_id"],
                    "verify_aud": False,
                },
            )
        except (PyJWTError, TypeError, OverflowError):
            raise unauthorized() from None

        if (
            claims["token_use"] != "access"
            or claims["client_id"] != self.client_id
            or not claims["sub"].strip()
        ):
            raise unauthorized()
        groups = claims.get("cognito:groups", [])
        if not isinstance(groups, list) or any(not isinstance(group, str) for group in groups):
            raise unauthorized()
        return Identity(self.issuer, claims["sub"], self.admin_group in groups and claims["sub"] == self.admin_subject)


def unauthorized() -> HTTPException:
    return HTTPException(401, headers={"WWW-Authenticate": "Bearer"})


def authenticated_identity(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Identity:
    if credentials is None:
        raise unauthorized()
    verifier = getattr(request.app.state, "token_verifier", None)
    if verifier is None:
        raise HTTPException(503)
    return verifier.verify(credentials.credentials)


def require_admin(
    identity: Annotated[Identity, Depends(authenticated_identity)],
) -> Identity:
    if not identity.is_admin:
        raise HTTPException(403)
    return identity


def require_portfolio_owner(db: Connection, identity: Identity, portfolio_id: UUID) -> UUID:
    row = db.execute(
        """
        SELECT portfolios.owner_id
        FROM portfolios
        JOIN users ON users.id = portfolios.owner_id
        WHERE portfolios.id = %s AND users.cognito_issuer = %s AND users.cognito_subject = %s
        """,
        (portfolio_id, identity.issuer, identity.subject),
    ).fetchone()
    if row is None:
        raise HTTPException(404)
    return row[0]
