import json
from threading import RLock
from typing import Any

from .models import (
    DeploymentAccepted,
    ActiveProjectDeployment,
    DeploymentRequest,
    DeploymentStatus,
    PreviewStatus,
    RuntimePolicy,
    RuntimeRoute,
    ProjectDomain,
    VisitorSession,
)


class InMemoryDeploymentStore:
    def __init__(self) -> None:
        self.lock = RLock()
        self.requests: dict[str, DeploymentAccepted] = {}
        self.deployments: dict[str, DeploymentStatus] = {}
        self.previews: dict[str, PreviewStatus] = {}
        self.policy = RuntimePolicy()
        self.sessions: dict[str, VisitorSession] = {}
        self.active_deployments: dict[str, ActiveProjectDeployment] = {}
        self.runtime_routes: dict[str, RuntimeRoute] = {}
        self.project_domains: dict[str, ProjectDomain] = {}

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

    def list_previews(self, portfolio_id: str) -> list[PreviewStatus]:
        return [preview for preview in self.previews.values() if preview.portfolioId == portfolio_id]

    def get_policy(self) -> RuntimePolicy:
        return self.policy

    def save_policy(self, policy: RuntimePolicy) -> None:
        self.policy = policy

    def get_visitor_session(self, session_id: str) -> VisitorSession | None:
        return self.sessions.get(session_id)

    def save_visitor_session(self, session: VisitorSession) -> None:
        self.sessions[session.visitorSessionId] = session

    def delete_visitor_session(self, session_id: str) -> None:
        self.sessions.pop(session_id, None)

    def list_visitor_sessions(self, portfolio_id: str) -> list[VisitorSession]:
        return [session for session in self.sessions.values() if session.portfolioId == portfolio_id]

    def get_active_deployment(self, project_id: str) -> ActiveProjectDeployment | None:
        return self.active_deployments.get(project_id)

    def save_active_deployment(self, deployment: ActiveProjectDeployment) -> None:
        self.active_deployments[deployment.projectId] = deployment

    def get_runtime_route(self, task_arn: str) -> RuntimeRoute | None:
        return self.runtime_routes.get(task_arn)

    def save_runtime_route(self, route: RuntimeRoute) -> None:
        self.runtime_routes[route.taskArn] = route

    def get_project_domain(self, project_id: str) -> ProjectDomain | None:
        return self.project_domains.get(project_id)

    def save_project_domain(self, domain: ProjectDomain) -> None:
        self.project_domains[domain.projectId] = domain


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
        **({"githubTokenSecretName": request.githubTokenSecretName} if request.githubTokenSecretName else {}),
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


class SsmRuntimePolicyStore:
    def __init__(self, client: Any, parameter_name: str) -> None:
        self.client = client
        self.parameter_name = parameter_name

    def get_policy(self) -> RuntimePolicy:
        response = self.client.get_parameter(Name=self.parameter_name)
        return RuntimePolicy.model_validate_json(response["Parameter"]["Value"])

    def save_policy(self, policy: RuntimePolicy) -> None:
        self.client.put_parameter(
            Name=self.parameter_name,
            Type="String",
            Value=policy.model_dump_json(),
            Overwrite=True,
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

    def _scan(self, entity_type: str, model: type[Any]) -> list[Any]:
        items: list[dict[str, Any]] = []
        kwargs: dict[str, Any] = {
            "FilterExpression": "entityType = :entityType",
            "ExpressionAttributeValues": {":entityType": entity_type},
        }
        while True:
            response = self.table.scan(**kwargs)
            items.extend(response.get("Items", []))
            if "LastEvaluatedKey" not in response:
                break
            kwargs["ExclusiveStartKey"] = response["LastEvaluatedKey"]
        return [model.model_validate(item["payload"]) for item in items]

    def list_previews(self, portfolio_id: str) -> list[PreviewStatus]:
        return [preview for preview in self._scan("PREVIEW", PreviewStatus) if preview.portfolioId == portfolio_id]

    def get_policy(self) -> RuntimePolicy:
        return self._get("RUNTIME_POLICY#GLOBAL", RuntimePolicy) or RuntimePolicy()

    def save_policy(self, policy: RuntimePolicy) -> None:
        self._save("RUNTIME_POLICY#GLOBAL", "RUNTIME_POLICY", policy)

    def get_visitor_session(self, session_id: str) -> VisitorSession | None:
        return self._get(f"VISITOR_SESSION#{session_id}", VisitorSession)

    def save_visitor_session(self, session: VisitorSession) -> None:
        self._save(f"VISITOR_SESSION#{session.visitorSessionId}", "VISITOR_SESSION", session)

    def delete_visitor_session(self, session_id: str) -> None:
        self.table.delete_item(Key={"entityKey": f"VISITOR_SESSION#{session_id}"})

    def list_visitor_sessions(self, portfolio_id: str) -> list[VisitorSession]:
        return [session for session in self._scan("VISITOR_SESSION", VisitorSession) if session.portfolioId == portfolio_id]

    def get_active_deployment(self, project_id: str) -> ActiveProjectDeployment | None:
        return self._get(f"PROJECT#{project_id}", ActiveProjectDeployment)

    def save_active_deployment(self, deployment: ActiveProjectDeployment) -> None:
        self._save(f"PROJECT#{deployment.projectId}", "ACTIVE_PROJECT_DEPLOYMENT", deployment)

    def get_runtime_route(self, task_arn: str) -> RuntimeRoute | None:
        return self._get(f"TASK#{task_arn}", RuntimeRoute)

    def save_runtime_route(self, route: RuntimeRoute) -> None:
        self._save(f"TASK#{route.taskArn}", "RUNTIME_ROUTE", route)

    def get_project_domain(self, project_id: str) -> ProjectDomain | None:
        return self._get(f"DOMAIN#{project_id}", ProjectDomain)

    def save_project_domain(self, domain: ProjectDomain) -> None:
        self._save(f"DOMAIN#{domain.projectId}", "PROJECT_DOMAIN", domain)
