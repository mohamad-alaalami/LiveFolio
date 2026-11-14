from fastapi import FastAPI, HTTPException, status

from .factory import create_service
from .models import (
    DeploymentAccepted,
    DeploymentRequest,
    DeploymentStatus,
    PortfolioRuntimeStatus,
    PortfolioVisit,
    PreviewAction,
    PreviewStatus,
    ProjectDomainRetirement,
    ProjectDomainStatus,
    RuntimePolicy,
    VisitorHeartbeat,
    VisitorSession,
)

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


@app.get("/v1/runtime-policy", response_model=RuntimePolicy)
def get_runtime_policy() -> RuntimePolicy:
    return service.get_policy()


@app.put("/v1/runtime-policy", response_model=RuntimePolicy)
def update_runtime_policy(policy: RuntimePolicy) -> RuntimePolicy:
    return service.update_policy(policy)


@app.post(
    "/v1/portfolio-visits",
    response_model=PortfolioRuntimeStatus,
    status_code=status.HTTP_202_ACCEPTED,
)
def open_portfolio(visit: PortfolioVisit) -> PortfolioRuntimeStatus:
    return service.open_portfolio(visit)


@app.put("/v1/visitor-sessions/heartbeat", response_model=VisitorSession)
def visitor_heartbeat(heartbeat: VisitorHeartbeat) -> VisitorSession:
    try:
        return service.heartbeat(heartbeat)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.delete("/v1/portfolios/{portfolio_id}/visitor-sessions/{session_id}", status_code=204)
def close_visitor_session(portfolio_id: str, session_id: str) -> None:
    if not service.close_session(portfolio_id, session_id):
        raise HTTPException(status_code=404, detail="visitor session not found")


@app.post("/v1/previews/start", response_model=PreviewStatus, status_code=status.HTTP_202_ACCEPTED)
def start_preview(action: PreviewAction) -> PreviewStatus:
    try:
        return service.start(action)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except PermissionError as error:
        if str(error) == "preview runtime is disabled":
            raise HTTPException(status_code=503, detail=str(error)) from error
        raise HTTPException(status_code=403, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.post("/v1/previews/stop", response_model=PreviewStatus)
def stop_preview(action: PreviewAction) -> PreviewStatus:
    return service.stop(action)


@app.get("/v1/previews/{project_id}", response_model=PreviewStatus)
def preview_status(project_id: str) -> PreviewStatus:
    return service.preview_status(project_id)


@app.get("/v1/project-domains/{project_id}", response_model=ProjectDomainStatus)
def project_domain_status(project_id: str) -> ProjectDomainStatus:
    try:
        return service.project_domain_status(project_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@app.post("/v1/project-domains/{project_id}/retire", response_model=ProjectDomainStatus)
def retire_project_domain(
    project_id: str, request: ProjectDomainRetirement
) -> ProjectDomainStatus:
    try:
        return service.request_domain_retirement(request.portfolioId, project_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
