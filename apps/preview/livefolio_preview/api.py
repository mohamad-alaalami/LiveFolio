from fastapi import FastAPI, HTTPException, status

from .factory import create_service
from .models import DeploymentAccepted, DeploymentRequest, DeploymentStatus, PreviewAction, PreviewStatus

app = FastAPI(title="LiveFolio Preview Service", version="0.1.0")
service = create_service()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/deployments", response_model=DeploymentAccepted, status_code=status.HTTP_202_ACCEPTED)
def deploy(request: DeploymentRequest) -> DeploymentAccepted:
    return service.deploy(request)


@app.get("/v1/deployments/{job_id}", response_model=DeploymentStatus)
def deployment_status(job_id: str) -> DeploymentStatus:
    result = service.deployment_status(job_id)
    if result is None:
        raise HTTPException(status_code=404, detail="deployment job not found")
    return result


@app.post("/v1/previews/start", response_model=PreviewStatus, status_code=status.HTTP_202_ACCEPTED)
def start_preview(action: PreviewAction) -> PreviewStatus:
    return service.start(action)


@app.post("/v1/previews/stop", response_model=PreviewStatus)
def stop_preview(action: PreviewAction) -> PreviewStatus:
    return service.stop(action)


@app.get("/v1/previews/{project_id}", response_model=PreviewStatus)
def preview_status(project_id: str) -> PreviewStatus:
    return service.preview_status(project_id)
