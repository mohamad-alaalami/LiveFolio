import json
from threading import RLock
from typing import Any

from .models import DeploymentAccepted, DeploymentRequest, DeploymentStatus, PreviewStatus


class InMemoryDeploymentStore:
    def __init__(self) -> None:
        self.lock = RLock()
        self.requests: dict[str, DeploymentAccepted] = {}
        self.deployments: dict[str, DeploymentStatus] = {}
        self.previews: dict[str, PreviewStatus] = {}

    def get_request(self, request_id: str) -> DeploymentAccepted | None:
        return self.requests.get(request_id)

    def save_request(self, accepted: DeploymentAccepted) -> None:
        self.requests[accepted.requestId] = accepted

    def get_deployment(self, job_id: str) -> DeploymentStatus | None:
        return self.deployments.get(job_id)

    def save_deployment(self, deployment: DeploymentStatus) -> None:
        self.deployments[deployment.jobId] = deployment

    def get_preview(self, project_id: str) -> PreviewStatus | None:
        return self.previews.get(project_id)

    def save_preview(self, preview: PreviewStatus) -> None:
        self.previews[preview.projectId] = preview


class InMemoryDeploymentQueue:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    def enqueue(self, job_id: str, request: DeploymentRequest) -> None:
        self.messages.append(build_queue_message(job_id, request))


def build_queue_message(job_id: str, request: DeploymentRequest) -> dict[str, Any]:
    """Build an internal message containing names, never secret values."""
    return {
        "version": 1,
        "jobId": job_id,
        "requestId": request.requestId,
        "portfolioDeploymentId": request.portfolioDeploymentId,
        "portfolioId": request.portfolioId,
        "projectId": request.projectId,
        "repositoryUrl": str(request.repositoryUrl),
        "revision": request.revision,
        "dockerfilePath": request.dockerfilePath,
        "containerPort": request.containerPort,
        "healthCheckPath": request.healthCheckPath,
        "environmentVariables": request.environmentVariables,
        "secretNames": request.secretNames,
    }


class SqsDeploymentQueue:
    def __init__(self, client: Any, queue_url: str) -> None:
        self.client = client
        self.queue_url = queue_url

    def enqueue(self, job_id: str, request: DeploymentRequest) -> None:
        self.client.send_message(
            QueueUrl=self.queue_url,
            MessageBody=json.dumps(build_queue_message(job_id, request), separators=(",", ":")),
        )


class DynamoDeploymentStore:
    def __init__(self, table: Any) -> None:
        self.table = table

    def _get(self, key: str, model: type[Any]) -> Any | None:
        item = self.table.get_item(Key={"entityKey": key}, ConsistentRead=True).get("Item")
        return model.model_validate(item["payload"]) if item else None

    def _save(self, key: str, entity_type: str, model: Any) -> None:
        self.table.put_item(
            Item={
                "entityKey": key,
                "entityType": entity_type,
                "payload": model.model_dump(mode="json"),
            }
        )

    def get_request(self, request_id: str) -> DeploymentAccepted | None:
        return self._get(f"REQUEST#{request_id}", DeploymentAccepted)

    def save_request(self, accepted: DeploymentAccepted) -> None:
        self._save(f"REQUEST#{accepted.requestId}", "REQUEST", accepted)

    def get_deployment(self, job_id: str) -> DeploymentStatus | None:
        return self._get(f"JOB#{job_id}", DeploymentStatus)

    def save_deployment(self, deployment: DeploymentStatus) -> None:
        self._save(f"JOB#{deployment.jobId}", "JOB", deployment)

    def get_preview(self, project_id: str) -> PreviewStatus | None:
        return self._get(f"PREVIEW#{project_id}", PreviewStatus)

    def save_preview(self, preview: PreviewStatus) -> None:
        self._save(f"PREVIEW#{preview.projectId}", "PREVIEW", preview)
