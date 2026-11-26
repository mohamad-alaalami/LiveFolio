"""Run the real platform API with isolated data and simulated AWS services."""

import os
import sys
from hashlib import sha256
from pathlib import Path
from time import time
from uuid import uuid4

import json

import jwt
import psycopg
import uvicorn
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps/api"))

import project_builds
import public_previews
import project_secrets
from authorization import CognitoTokenVerifier


issuer = "https://accounts.example.test/pool"
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
verifier = CognitoTokenVerifier(issuer, "browser-test", "admins", "owner")
jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
verifier.keys.get_signing_keys = lambda: [jwt.PyJWK(dict(jwk, kid="e2e"), algorithm="RS256")]
for name in ("COGNITO_ISSUER", "COGNITO_CLIENT_ID", "COGNITO_ADMIN_GROUP", "COGNITO_ADMIN_SUBJECT"):
    os.environ.pop(name, None)

from main import create_app

app = create_app(verifier)


@app.get("/__e2e/token/{subject}")
def token(subject: str):
    now = int(time())
    return {"access_token": jwt.encode({
        "iss": issuer, "sub": subject, "client_id": "browser-test",
        "token_use": "access", "iat": now, "exp": now + 300,
    }, key, algorithm="RS256", headers={"kid": "e2e"}), "expires_in": 300}


failed_save = False
published_dir = None


@app.middleware("http")
async def fail_first_draft_save(request: Request, call_next):
    global failed_save
    if not failed_save and request.method == "PATCH" and request.url.path == "/api/portfolio/draft/personal":
        failed_save = True
        return JSONResponse({"error": {"code": "service_unavailable"}}, status_code=503)
    return await call_next(request)


jobs = {}
sessions = {}
launches = set()


@app.get("/__e2e/static/{subdomain}")
def static_site(subdomain: str):
    """The static file the worker wrote for a portfolio (served by the CDN in AWS)."""
    path = Path(os.environ["PUBLISHED_DIR"]) / "published" / subdomain / "site.json"
    if not path.is_file():
        raise HTTPException(404)
    return JSONResponse(json.loads(path.read_text(encoding="utf-8")))


@app.get("/__e2e/preview-counts")
def preview_counts():
    return {"builds": sum(job.startswith("job-") for job in jobs),
            "configurationRedeploys": sum(job.startswith("config-") for job in jobs)}


def preview(method, path, payload=None, **kwargs):
    name = path.rsplit("/", 1)[-1]
    if method == "GET" and path == "/v1/runtime-policy":
        return {"activationMode": "MANUAL", "prewarmProjectCount": 0,
                "maxRunningContainersPerPortfolio": 5, "allowActiveOverflow": True,
                "idleTimeoutMinutes": 10, "replacementPolicy": "INACTIVE_LRU",
                "heartbeatIntervalSeconds": 30, "sessionExpirationSeconds": 120,
                "startupTimeoutSeconds": 180}
    if method == "PUT" and path.endswith("/secrets"):
        assert payload["values"] == {"DEMO_API_KEY": "browser-secret-value"}
        return {"projectId": path.split("/")[-2], "portfolioId": payload["portfolioId"],
                "versionId": sha256(payload["requestId"].encode()).hexdigest(), "names": ["DEMO_API_KEY"]}
    if method == "POST" and path.endswith("/redeploy"):
        project = path.split("/")[-2]
        prior = next(job for job in jobs.values() if job["projectId"] == project)
        job_id = "config-" + uuid4().hex
        jobs[job_id] = {**prior, **payload, "projectId": project}
        return {"jobId": job_id, "requestId": payload["requestId"], "projectId": project, "state": "IMAGE_READY"}
    if method == "POST" and path == "/v1/deployments":
        job_id = "job-" + uuid4().hex
        jobs[job_id] = payload
        return {"jobId": job_id, "requestId": payload["requestId"], "projectId": payload["projectId"], "state": "QUEUED"}
    if method == "GET" and path.startswith("/v1/deployments/"):
        job = jobs[name]
        return {"jobId": name, "projectId": job["projectId"], "portfolioId": job["portfolioId"],
                "state": "IMAGE_READY", "commitSha": "sample-commit", "imageUri": "fixture/image"}
    if method == "GET" and path.startswith("/v1/project-domains/"):
        job = next(job for job in jobs.values() if job["projectId"] == name)
        return {"projectId": name, "portfolioId": job["portfolioId"], "state": "READY"}
    if path == "/v1/portfolio-visits":
        assert set(payload["deploymentJobIds"]) == set(payload["projectIds"])
        assert all(jobs[job]["projectId"] == project for project, job in payload["deploymentJobIds"].items())
        sid = "vs-" + sha256(payload["requestId"].encode()).hexdigest()[:32]
        sessions[sid] = payload
        return {"portfolioId": payload["portfolioId"], "visitorSessionId": sid,
                "policy": {"heartbeatIntervalSeconds": 30, "startupTimeoutSeconds": 30}}
    if path == "/v1/previews/start":
        session = sessions[payload["visitorSessionId"]]
        assert payload["deploymentJobId"] == session["deploymentJobIds"][payload["projectId"]]
        if payload["portfolioId"] != session["portfolioId"] or payload["projectId"] not in session["projectIds"]:
            raise HTTPException(403)
        launches.add(payload["projectId"])
        return {"projectId": payload["projectId"], "portfolioId": payload["portfolioId"], "state": "STARTING"}
    if method == "GET" and path.startswith("/v1/previews/") and name in launches:
        job = next(job for job in jobs.values() if job["projectId"] == name)
        return {"projectId": name, "portfolioId": job["portfolioId"], "state": "READY",
                "previewUrl": "https://fixturepreview.cloudfront.net/"}
    if path == "/v1/visitor-sessions/heartbeat":
        return None
    raise AssertionError(f"Unexpected preview request: {method} {path}")


project_builds.preview_request = preview
public_previews.preview_request = preview
project_secrets.preview_request = preview


if __name__ == "__main__":
    import tempfile

    # Publishing runs in the API process's worker and writes static files to a temp directory.
    os.environ["PUBLISHED_DIR"] = tempfile.mkdtemp(prefix="livefolio-published-")
    os.environ["PUBLISH_WORKER_ENABLED"] = "true"
    database = os.environ["TEST_DATABASE_URL"]
    schema = "a29_test_" + uuid4().hex
    os.environ["DATABASE_URL"] = psycopg.conninfo.make_conninfo(database, options=f"-c search_path={schema}")
    with psycopg.connect(database, autocommit=True) as connection:
        connection.execute(f"CREATE SCHEMA {schema}")
        try:
            config = Config(str(Path(__file__).resolve().parents[2] / "apps/api/alembic.ini"))
            engine = create_engine(
                make_url(database).set(drivername="postgresql+psycopg"),
                connect_args={"options": f"-c search_path={schema}"}, poolclass=NullPool,
            )
            with engine.connect() as migration_connection:
                config.attributes["connection"] = migration_connection
                command.upgrade(config, "head")
            uvicorn.run(app, host="127.0.0.1", port=int(os.environ["A29_API_PORT"]))
        finally:
            connection.execute(f"DROP SCHEMA {schema} CASCADE")
