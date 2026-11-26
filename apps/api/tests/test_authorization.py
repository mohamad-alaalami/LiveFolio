import json
from time import time
from typing import Annotated

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends
from fastapi.testclient import TestClient

from authorization import CognitoTokenVerifier, Identity, authenticated_identity, require_admin
from main import create_app


ISSUER = "https://issuer.example.test/pool"


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def verifier(key, monkeypatch):
    verifier = CognitoTokenVerifier(ISSUER, "web-client", "test-admins", "developer")
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update(kid="test-key", alg="RS256")
    monkeypatch.setattr(verifier.keys, "fetch_data", lambda: {"keys": [jwk]})
    return verifier


@pytest.fixture
def token(key):
    def sign(**overrides):
        now = int(time())
        claims = {
            "iss": ISSUER, "sub": "developer", "client_id": "web-client",
            "token_use": "access", "iat": now - 30, "exp": now + 300,
        }
        return jwt.encode(
            claims | overrides, key, algorithm="RS256", headers={"kid": "test-key"}
        )

    return sign


def build_test_client(verifier):
    app = create_app(verifier)

    @app.get("/test/identity")
    def identity(user: Annotated[Identity, Depends(authenticated_identity)], count: int):
        return {"subject": user.subject, "count": count}

    @app.get("/test/admin")
    def admin(_user: Annotated[Identity, Depends(require_admin)]):
        return {"ok": True}

    @app.get("/test/failure")
    def failure():
        raise RuntimeError("private details")

    return TestClient(app, raise_server_exceptions=False)


def auth_header(token):
    return {"Authorization": f"Bearer {token}"}


def test_valid_developer_and_admin(verifier, token):
    client = build_test_client(verifier)
    developer = auth_header(token())
    administrator = auth_header(token(**{"cognito:groups": ["test-admins"]}))

    assert client.get("/test/identity?count=1", headers=developer).json() == {
        "subject": "developer", "count": 1
    }
    denied = client.get("/test/admin", headers=developer)
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "forbidden"
    assert client.get("/test/admin", headers=administrator).status_code == 200
    old_admin_token = auth_header(token(sub="former-admin", **{"cognito:groups": ["test-admins"]}))
    assert client.get("/test/admin", headers=old_admin_token).status_code == 403


@pytest.mark.parametrize("claims", [
    {"client_id": "wrong-client"},
    {"iss": "https://wrong.example.test"},
    {"token_use": "id"},
    {"exp": 0},
    {"cognito:groups": "test-admins"},
    {"sub": ""},
    {"iat": None},
    {"exp": float("inf")},
])
def test_invalid_token_claims_are_rejected(verifier, token, claims):
    response = build_test_client(verifier).get("/test/admin", headers=auth_header(token(**claims)))
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_missing_and_forged_credentials(verifier):
    client = build_test_client(verifier)
    forged_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = int(time())
    forged_token = jwt.encode(
        {"iss": ISSUER, "sub": "developer", "iat": now, "exp": now + 300,
         "token_use": "access", "client_id": "web-client"},
        forged_key, algorithm="RS256", headers={"kid": "test-key"},
    )

    for headers in ({}, auth_header("broken.token"), auth_header(forged_token)):
        response = client.get("/test/admin", headers=headers)
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "unauthorized"


def test_errors_use_same_shape_and_hide_internal_details(verifier, token):
    client = build_test_client(verifier)
    invalid = client.get("/test/identity?count=wrong", headers=auth_header(token()))
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"

    failure = client.get("/test/failure")
    assert failure.status_code == 500
    assert failure.json()["error"]["code"] == "internal_error"
    assert "private details" not in failure.text


def test_missing_configuration_fails_closed():
    client = build_test_client(None)
    assert client.get("/health").status_code == 200
    response = client.get("/test/admin", headers=auth_header("any-value"))
    assert response.status_code == 503


def test_account_session_reports_only_verified_identity_and_role(verifier, token):
    client = TestClient(create_app(verifier))
    assert client.get("/api/session").status_code == 401
    assert client.get("/api/session", headers=auth_header(token(token_use="id"))).status_code == 401

    for groups, role in [([], "developer"), (["test-admins"], "admin")]:
        result = client.get(
            "/api/session", headers=auth_header(token(**{"cognito:groups": groups}))
        )
        assert result.status_code == 200
        assert result.json() == {"subject": "developer", "role": role}
        assert result.headers["Cache-Control"] == "no-store"


def test_admin_policy_rejects_developers_and_proxies_only_valid_changes(verifier, token, monkeypatch):
    policy = {
        "activationMode": "MANUAL", "prewarmProjectCount": 3,
        "maxRunningContainersPerPortfolio": 5, "allowActiveOverflow": True,
        "idleTimeoutMinutes": 10, "replacementPolicy": "INACTIVE_LRU",
        "heartbeatIntervalSeconds": 30, "sessionExpirationSeconds": 90, "startupTimeoutSeconds": 180,
    }
    calls = []
    stale = False

    def preview(method, path, body=None):
        nonlocal policy
        calls.append((method, path, body))
        if method == "PUT" and not stale:
            policy = body
        return policy

    monkeypatch.setattr("admin.preview_request", preview)
    client = TestClient(create_app(verifier))
    developer = auth_header(token())
    admin = auth_header(token(**{"cognito:groups": ["test-admins"]}))
    path = "/api/admin/runtime-policy"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=developer).status_code == 403
    assert client.put(path, headers=developer, json=policy).status_code == 403
    for change in (
        {"idleTimeoutMinutes": 1}, {"activationMode": "UNKNOWN"}, {"prewarmProjectCount": -1},
        {"maxRunningContainersPerPortfolio": 0}, {"sessionExpirationSeconds": 30},
        {"maxRuntimeMinutes": 60},
    ):
        assert client.put(path, headers=admin, json=policy | change).status_code == 422
    assert calls == []
    initial = client.get(path, headers=admin)
    assert initial.json() == policy
    assert initial.headers["Cache-Control"] == "no-store"
    original = policy
    next_policy = policy | {"activationMode": "PREWARM_FIRST_N", "prewarmProjectCount": 6,
                            "maxRunningContainersPerPortfolio": 2, "idleTimeoutMinutes": 5}
    assert client.put(path, headers=admin, json=next_policy).json() == next_policy
    assert client.get(path, headers=admin).json() == next_policy

    stale = True
    assert client.put(path, headers=admin, json=original).status_code == 503
    assert calls == [("GET", "/v1/runtime-policy", None), ("PUT", "/v1/runtime-policy", next_policy),
                     ("GET", "/v1/runtime-policy", None), ("PUT", "/v1/runtime-policy", original)]


def test_every_admin_route_checks_the_signed_role_before_accessing_services(verifier, token, monkeypatch):
    from uuid import uuid4

    from fastapi.routing import APIRoute

    from admin import router
    from portfolio_entry import portfolio_db

    def unexpected_call():
        pytest.fail("Denied admin request reached a dependency")

    monkeypatch.setattr("admin.preview_request", lambda *args, **kwargs: unexpected_call())
    app = create_app(verifier)
    app.dependency_overrides[portfolio_db] = unexpected_call
    client = TestClient(app)
    developer = auth_header(token())
    expired_admin = auth_header(token(exp=0, **{"cognito:groups": ["test-admins"]}))

    admin_routes = [route for route in router.routes if isinstance(route, APIRoute)
                    and route.path.startswith("/api/admin/")]
    assert admin_routes
    for route in admin_routes:
        path = route.path.format(**{name: uuid4() for name in route.param_convertors})
        for method in route.methods:
            for headers, expected in (({}, 401), (developer, 403), (expired_admin, 401)):
                result = client.request(method, path, headers=headers, json={})
                assert result.status_code == expected, (method, path, result.json())
