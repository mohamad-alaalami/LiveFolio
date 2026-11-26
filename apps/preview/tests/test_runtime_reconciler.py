import importlib.util
import json
import os
import sys
import types
from pathlib import Path

os.environ.setdefault("PREVIEW_STATE_TABLE", "table")
os.environ.setdefault("PREVIEW_ECS_CLUSTER_ARN", "arn:cluster/previews")
os.environ.setdefault("PREVIEW_RUNTIME_POLICY_PARAMETER", "/runtime-policy")


class Table:
    updates: list[dict]
    deleted: list[dict]

    def __init__(self) -> None:
        self.updates = []
        self.deleted = []

    def scan(self, **_: object) -> dict:
        return {
            "Items": [
                {
                    "entityKey": "VISITOR_SESSION#expired",
                    "entityType": "VISITOR_SESSION",
                    "payload": {
                        "portfolioId": "portfolio-one",
                        "expiresAt": "2000-01-01T00:00:00+00:00",
                    },
                },
                {
                    "entityKey": "TASK#arn:task/healthy",
                    "entityType": "RUNTIME_ROUTE",
                    "payload": {
                        "taskArn": "arn:task/healthy",
                        "targetGroupArn": "arn:target-group/healthy",
                    },
                },
                {
                    "entityKey": "PREVIEW#healthy",
                    "entityType": "PREVIEW",
                    "payload": {
                        "portfolioId": "portfolio-one",
                        "projectId": "healthy",
                        "taskArn": "arn:task/healthy",
                        "state": "HEALTH_CHECKING",
                        "startedAt": "2999-01-01T00:00:00+00:00",
                    },
                },
                {
                    "entityKey": "PREVIEW#idle",
                    "entityType": "PREVIEW",
                    "payload": {
                        "portfolioId": "portfolio-one",
                        "projectId": "idle",
                        "taskArn": "arn:task/idle",
                        "state": "READY",
                        "startedAt": "2000-01-01T00:00:00+00:00",
                    },
                },
            ]
        }

    def update_item(self, **kwargs: object) -> None:
        self.updates.append(kwargs)

    def delete_item(self, **kwargs: object) -> None:
        self.deleted.append(kwargs)


class Ecs:
    def describe_tasks(self, **kwargs):
        return {"tasks": []}

    stopped: list[dict]

    def __init__(self) -> None:
        self.stopped = []

    def stop_task(self, **kwargs: object) -> None:
        self.stopped.append(kwargs)


class Elb:
    def describe_target_health(self, **_: object) -> dict:
        return {"TargetHealthDescriptions": [{"TargetHealth": {"State": "healthy"}}]}


class Ssm:
    def get_parameter(self, **_: object) -> dict:
        return {"Parameter": {"Value": json.dumps({"idleTimeoutMinutes": 10})}}


table = Table()
ecs = Ecs()
clients = {"ecs": ecs, "elbv2": Elb(), "ssm": Ssm()}
boto3 = types.SimpleNamespace(
    client=lambda name: clients[name],
    resource=lambda _: types.SimpleNamespace(Table=lambda _: table),
)
sys.modules["boto3"] = boto3

path = Path(__file__).parents[1] / "lambdas" / "runtime_reconciler.py"
spec = importlib.util.spec_from_file_location("runtime_reconciler_test", path)
module = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(module)


def test_reconciler_expires_sessions_marks_ready_and_stops_idle() -> None:
    table.updates = []
    table.deleted = []
    ecs.stopped = []
    module.handler({}, None)
    assert table.deleted == [{"Key": {"entityKey": "VISITOR_SESSION#expired"}}]
    assert ecs.stopped[0]["task"] == "arn:task/idle"
    states = [update["ExpressionAttributeValues"][":state"] for update in table.updates]
    assert "READY" in states
    assert "STOPPING" in states
