from fastapi.testclient import TestClient

from livefolio_preview.api import app

client = TestClient(app)


def deployment_request(request_id: str = "request-123") -> dict:
    return {
        "version": 1,
        "requestId": request_id,
        "portfolioDeploymentId": "portfolio-deployment-100",
        "portfolioId": "portfolio-123",
        "projectId": "project-123",
        "repositoryUrl": "https://github.com/example/project",
        "revision": "main",
        "dockerfilePath": "Dockerfile",
        "containerPort": 3000,
        "healthCheckPath": "/health",
        "environmentVariables": {"NODE_ENV": "production"},
        "secretNames": ["DATABASE_URL"],
    }


def test_health() -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_deploy_is_idempotent() -> None:
    first = client.post("/v1/deployments", json=deployment_request("request-idempotent"))
    second = client.post("/v1/deployments", json=deployment_request("request-idempotent"))
    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["jobId"] == second.json()["jobId"]
    assert second.json()["duplicate"] is True


def test_rejects_unsafe_dockerfile_path() -> None:
    request = deployment_request("request-unsafe")
    request["dockerfilePath"] = "../Dockerfile"
    assert client.post("/v1/deployments", json=request).status_code == 422


def test_preview_start_is_deduplicated_and_can_stop() -> None:
    action = {"requestId": "request-start", "projectId": "project-start"}
    first = client.post("/v1/previews/start", json=action)
    second = client.post("/v1/previews/start", json=action)
    assert first.status_code == 202
    assert first.json()["previewSessionId"] == second.json()["previewSessionId"]
    stopped = client.post("/v1/previews/stop", json=action)
    assert stopped.json()["state"] == "STOPPED"
