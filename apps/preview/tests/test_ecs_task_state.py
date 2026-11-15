import importlib.util
import os
import sys
import types
from pathlib import Path

os.environ.setdefault("PREVIEW_STATE_TABLE", "table")
os.environ.setdefault("PREVIEW_HTTP_LISTENER_ARN", "arn:listener/http")
os.environ.setdefault("PREVIEW_VPC_ID", "vpc-123")


class Table:
    updates: list[dict]

    def __init__(self) -> None:
        self.updates = []

    def get_item(self, **_: object) -> dict:
        return {
            "Item": {
                "payload": {
                    "taskArn": "arn:task/one",
                    "portfolioId": "portfolio-one",
                    "projectId": "project-one",
                    "previewSessionId": "preview-one",
                    "routeToken": "private-origin-route-token-1234567890",
                    "distributionDomain": "d111.cloudfront.net",
                    "containerPort": 3000,
                    "healthCheckPath": "/health",
                }
            }
        }

    def update_item(self, **kwargs: object) -> None:
        self.updates.append(kwargs)


class Elb:
    registered: dict | None = None
    rule: dict | None = None

    def describe_rules(self, **_: object) -> dict:
        return {"Rules": []}

    def create_target_group(self, **_: object) -> dict:
        return {"TargetGroups": [{"TargetGroupArn": "arn:target-group/one"}]}

    def register_targets(self, **kwargs: object) -> None:
        self.registered = kwargs

    def create_rule(self, **kwargs: object) -> dict:
        self.rule = kwargs
        return {"Rules": [{"RuleArn": "arn:rule/one"}]}

    def delete_rule(self, **_: object) -> None:
        return None

    def delete_target_group(self, **_: object) -> None:
        return None


table = Table()
elb = Elb()
boto3 = types.SimpleNamespace(
    client=lambda _: elb,
    resource=lambda _: types.SimpleNamespace(Table=lambda _: table),
)
sys.modules["boto3"] = boto3

path = Path(__file__).parents[1] / "lambdas" / "ecs_task_state.py"
spec = importlib.util.spec_from_file_location("ecs_task_state_test", path)
module = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(module)


def test_running_task_registers_private_ip_and_host_rule() -> None:
    table.updates = []
    module.handler(
        {
            "detail": {
                "taskArn": "arn:task/one",
                "lastStatus": "RUNNING",
                "attachments": [
                    {
                        "details": [
                            {"name": "privateIPv4Address", "value": "10.40.0.25"}
                        ]
                    }
                ],
            }
        },
        None,
    )
    assert elb.registered == {
        "TargetGroupArn": "arn:target-group/one",
        "Targets": [{"Id": "10.40.0.25", "Port": 3000}],
    }
    conditions = elb.rule["Conditions"]
    assert conditions[0]["HttpHeaderConfig"] == {
        "HttpHeaderName": "X-Livefolio-Route",
        "Values": ["private-origin-route-token-1234567890"],
    }
    assert table.updates[-1]["ExpressionAttributeValues"][":state"] == "HEALTH_CHECKING"
