from threading import RLock
from uuid import uuid4

from .models import (
    DeploymentAccepted,
    DeploymentRequest,
    DeploymentState,
    DeploymentStatus,
    PreviewAction,
    PreviewStatus,
)


class PreviewService:
    """Domain service with replaceable persistence and AWS adapters."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._requests: dict[str, DeploymentAccepted] = {}
        self._deployments: dict[str, DeploymentStatus] = {}
        self._previews: dict[str, PreviewStatus] = {}

    def deploy(self, request: DeploymentRequest) -> DeploymentAccepted:
        with self._lock:
            existing = self._requests.get(request.requestId)
            if existing:
                return existing.model_copy(update={"duplicate": True})
            job_id = f"job-{uuid4().hex}"
            accepted = DeploymentAccepted(
                requestId=request.requestId,
                jobId=job_id,
                projectId=request.projectId,
                state=DeploymentState.QUEUED,
                duplicate=False,
            )
            self._requests[request.requestId] = accepted
            self._deployments[job_id] = DeploymentStatus(
                jobId=job_id,
                projectId=request.projectId,
                state=DeploymentState.QUEUED,
            )
            return accepted

    def deployment_status(self, job_id: str) -> DeploymentStatus | None:
        return self._deployments.get(job_id)

    def start(self, action: PreviewAction) -> PreviewStatus:
        with self._lock:
            existing = self._previews.get(action.projectId)
            if existing and existing.state in {
                DeploymentState.STARTING,
                DeploymentState.HEALTH_CHECKING,
                DeploymentState.READY,
            }:
                return existing
            status = PreviewStatus(
                projectId=action.projectId,
                state=DeploymentState.STARTING,
                previewSessionId=f"session-{uuid4().hex}",
            )
            self._previews[action.projectId] = status
            return status

    def stop(self, action: PreviewAction) -> PreviewStatus:
        with self._lock:
            status = PreviewStatus(projectId=action.projectId, state=DeploymentState.STOPPED)
            self._previews[action.projectId] = status
            return status

    def preview_status(self, project_id: str) -> PreviewStatus:
        return self._previews.get(
            project_id,
            PreviewStatus(projectId=project_id, state=DeploymentState.STOPPED),
        )
