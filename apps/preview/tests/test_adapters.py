import json

from livefolio_preview.adapters import InMemoryDeploymentQueue, SqsDeploymentQueue, SsmRuntimePolicyStore
from livefolio_preview.models import DeploymentRequest, RuntimePolicy


def request() -> DeploymentRequest:
    return DeploymentRequest.model_validate(
        {
            "version": 1,
            "requestId": "request-queue",
            "portfolioDeploymentId": "portfolio-deployment-queue",
            "portfolioId": "portfolio-queue",
            "projectId": "project-queue",
            "repositoryUrl": "https://github.com/example/project",
            "revision": "main",
            "dockerfilePath": "Dockerfile",
            "containerPort": 3000,
            "healthCheckPath": "/health",
            "environmentVariables": {"NODE_ENV": "production"},
            "secretNames": ["DATABASE_URL"],
        }
    )


def test_memory_queue_contains_no_secret_values() -> None:
    queue = InMemoryDeploymentQueue()
    queue.enqueue("job-queue", request())
    assert queue.messages[0]["secretNames"] == ["DATABASE_URL"]
    assert "secretValues" not in queue.messages[0]


def test_sqs_queue_serializes_internal_message() -> None:
    class Client:
        call: dict | None = None

        def send_message(self, **kwargs: object) -> None:
            self.call = kwargs

    client = Client()
    SqsDeploymentQueue(client, "https://sqs.example/queue").enqueue("job-queue", request())
    assert client.call is not None
    body = json.loads(str(client.call["MessageBody"]))
    assert body["jobId"] == "job-queue"
    assert body["repositoryUrl"] == "https://github.com/example/project"


def test_ssm_policy_store_round_trips_json() -> None:
    class Client:
        value = RuntimePolicy().model_dump_json()

        def get_parameter(self, **_: object) -> dict:
            return {"Parameter": {"Value": self.value}}

        def put_parameter(self, **kwargs: object) -> None:
            self.value = str(kwargs["Value"])

    client = Client()
    store = SsmRuntimePolicyStore(client, "/livefolio/dev/previews/runtime-policy")
    changed = RuntimePolicy(idleTimeoutMinutes=5, prewarmProjectCount=2)
    store.save_policy(changed)
    assert store.get_policy() == changed
