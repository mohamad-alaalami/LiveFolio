from typing import Any

import pytest

from livefolio_preview.ecs_runtime import EcsPreviewRuntime
from livefolio_preview.models import RuntimeLaunchSpec


class EcsClient:
    def describe_task_definition(self, **kwargs):
        raise AssertionError("Runtime must not require account-wide definition reads")

    def list_tasks(self, **kwargs):
        return {"taskArns": []}

    registered: dict[str, Any] | None = None
    run: dict[str, Any] | None = None
    stopped: dict[str, Any] | None = None

    def register_task_definition(self, **kwargs: Any) -> dict[str, Any]:
        self.registered = kwargs
        return {"taskDefinition": {"taskDefinitionArn": "arn:task-definition/preview:1"}}

    def run_task(self, **kwargs: Any) -> dict[str, Any]:
        self.run = kwargs
        return {
            "tasks": [
                {
                    "taskArn": "arn:task/one",
                    "taskDefinitionArn": kwargs["taskDefinition"],
                    "lastStatus": "PROVISIONING",
                    "desiredStatus": "RUNNING",
                }
            ],
            "failures": [],
        }

    def describe_tasks(self, **_: Any) -> dict[str, Any]:
        return {"tasks": [{"taskArn": "arn:task/one", "lastStatus": "RUNNING"}]}

    def stop_task(self, **kwargs: Any) -> dict[str, Any]:
        self.stopped = kwargs
        return {"task": {"taskArn": kwargs["task"], "lastStatus": "DEACTIVATING"}}


def runtime(client: EcsClient) -> EcsPreviewRuntime:
    return EcsPreviewRuntime(
        client,
        cluster_arn="arn:cluster/previews",
        subnet_ids=["subnet-one", "subnet-two"],
        security_group_id="sg-preview",
        execution_role_arn="arn:role/execution",
        task_role_arn="arn:role/task",
        log_group="/livefolio/dev/preview-tasks",
        aws_region="us-east-1",
    )


def spec() -> RuntimeLaunchSpec:
    return RuntimeLaunchSpec(
        requestId="launch-one",
        portfolioId="portfolio-one",
        projectId="project-one",
        previewSessionId="preview-one",
        imageUri="123456789012.dkr.ecr.us-east-1.amazonaws.com/previews:image",
        containerPort=3000,
        environmentVariables={"NODE_ENV": "production"},
    )


def test_start_registers_isolated_public_ip_fargate_task() -> None:
    client = EcsClient()
    task = runtime(client).start(spec())
    assert task.lastStatus == "PROVISIONING"
    assert client.registered is not None
    assert client.registered["networkMode"] == "awsvpc"
    assert client.registered["containerDefinitions"][0]["image"] == spec().imageUri
    assert client.run is not None
    network = client.run["networkConfiguration"]["awsvpcConfiguration"]
    assert network["assignPublicIp"] == "ENABLED"
    assert network["securityGroups"] == ["sg-preview"]


def test_describe_and_stop_use_configured_cluster() -> None:
    client = EcsClient()
    adapter = runtime(client)
    assert adapter.describe("project-one", "arn:task/one").lastStatus == "RUNNING"
    assert adapter.stop("project-one", "arn:task/one", "idle timeout").lastStatus == "DEACTIVATING"
    assert client.stopped == {
        "cluster": "arn:cluster/previews",
        "task": "arn:task/one",
        "reason": "idle timeout",
    }


def test_requires_two_subnets() -> None:
    with pytest.raises(ValueError, match="two public subnets"):
        EcsPreviewRuntime(
            EcsClient(),
            cluster_arn="cluster",
            subnet_ids=["one"],
            security_group_id="sg",
            execution_role_arn="execution",
            task_role_arn="task",
            log_group="logs",
            aws_region="us-east-1",
        )


def test_restart_reuses_definition_and_configuration_change_creates_new_revision():
    class Definitions(EcsClient):
        registrations = 0
        definition = None

        def describe_task_definition(self, **kwargs):
            if self.definition:
                return {"taskDefinition": self.definition}
            return super().describe_task_definition(**kwargs)

        def register_task_definition(self, **kwargs):
            self.registrations += 1
            self.definition = {**kwargs, "taskDefinitionArn": f"arn:definition/{self.registrations}"}
            return {"taskDefinition": self.definition}

    client = Definitions()
    adapter = runtime(client)
    first = adapter.start(spec())
    second = adapter.start(spec().model_copy(update={"requestId": "another-launch", "previewSessionId": "another-session"}))
    assert first.taskDefinitionArn == second.taskDefinitionArn
    assert client.registrations == 1
    assert client.definition["family"] == "livefolio-dev-previews-project-one"
    adapter.start(spec().model_copy(update={"imageUri": "ecr/different-image"}))
    assert client.registrations == 2


def test_definition_cache_survives_a_new_runtime_instance_without_storing_environment():
    class Table:
        items = {}

        def get_item(self, Key, **kwargs):
            return {"Item": self.items.get(Key["entityKey"], {})}

        def put_item(self, Item):
            self.items[Item["entityKey"]] = Item

    class Counting(EcsClient):
        registrations = 0

        def register_task_definition(self, **kwargs):
            self.registrations += 1
            return super().register_task_definition(**kwargs)

    table, client = Table(), Counting()
    first = runtime(client)
    first.definition_table = table
    first.start(spec())
    second = runtime(client)
    second.definition_table = table
    second.start(spec().model_copy(update={"requestId": "cold-start", "previewSessionId": "next-session"}))
    assert client.registrations == 1
    assert len(table.items) == 1
    assert all(set(item) == {"entityKey", "entityType", "taskDefinitionArn"} for item in table.items.values())
