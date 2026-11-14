from uuid import uuid4

from .adapters import InMemoryDeploymentQueue, InMemoryDeploymentStore
from .models import (
    DeploymentAccepted,
    DeploymentRequest,
    DeploymentState,
    DeploymentStatus,
    PreviewAction,
    PreviewStatus,
)
from .ports import DeploymentQueue, DeploymentStore


class PreviewService:
    """Domain service with replaceable persistence and AWS adapters."""

    def __init__(
        self,
        store: DeploymentStore | None = None,
        queue: DeploymentQueue | None = None,
    ) -> None:
        self.store = store or InMemoryDeploymentStore()
        self.queue = queue or InMemoryDeploymentQueue()

    def deploy(self, request: DeploymentRequest) -> DeploymentAccepted:
        with self.store.lock if isinstance(self.store, InMemoryDeploymentStore) else _NoopLock():
            existing = self.store.get_request(request.requestId)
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
            deployment = DeploymentStatus(
                jobId=job_id,
                projectId=request.projectId,
                state=DeploymentState.QUEUED,
            )
            self.store.save_request(accepted)
            self.store.save_deployment(deployment)
            self.queue.enqueue(job_id, request)
            return accepted

    def deployment_status(self, job_id: str) -> DeploymentStatus | None:
        return self.store.get_deployment(job_id)

    def start(self, action: PreviewAction) -> PreviewStatus:
        with self.store.lock if isinstance(self.store, InMemoryDeploymentStore) else _NoopLock():
            existing = self.store.get_preview(action.projectId)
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
            self.store.save_preview(status)
            return status

    def stop(self, action: PreviewAction) -> PreviewStatus:
        with self.store.lock if isinstance(self.store, InMemoryDeploymentStore) else _NoopLock():
            status = PreviewStatus(projectId=action.projectId, state=DeploymentState.STOPPED)
            self.store.save_preview(status)
            return status

    def preview_status(self, project_id: str) -> PreviewStatus:
        return self.store.get_preview(project_id) or PreviewStatus(
            projectId=project_id,
            state=DeploymentState.STOPPED,
        )


class _NoopLock:
    def __enter__(self) -> None: return None
    def __exit__(self, *_: object) -> None: return None
