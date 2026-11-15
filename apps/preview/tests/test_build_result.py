import importlib.util
import os
import sys
import types
from pathlib import Path

os.environ.setdefault("PREVIEW_STATE_TABLE", "table")


class Table:
    update: dict | None = None
    puts: list[dict] = []
    domain_exists = False

    def get_item(self, **_: object) -> dict:
        return {
            "Item": {
                "payload": {
                    "portfolioId": "portfolio-123",
                    "projectId": "project-123",
                    "containerPort": 3000,
                    "healthCheckPath": "/health",
                    "environmentVariables": {"NODE_ENV": "production"},
                    "secretNames": ["DATABASE_URL"],
                    "createdAt": "2026-11-14T10:00:00Z",
                }
            }
        }

    def update_item(self, **kwargs: object) -> None:
        self.update = kwargs

    def put_item(self, **kwargs: object) -> None:
        if kwargs["Item"]["entityKey"].startswith("DOMAIN#"):
            if self.domain_exists:
                from botocore.exceptions import ClientError

                raise ClientError(
                    {"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem"
                )
            self.domain_exists = True
        self.puts.append(kwargs)


class CodeBuild:
    build: dict = {}

    def batch_get_builds(self, **_: object) -> dict:
        return {"builds": [self.build]}


table = Table()
codebuild = CodeBuild()
boto3 = types.SimpleNamespace(
    client=lambda _: codebuild,
    resource=lambda _: types.SimpleNamespace(Table=lambda _: table),
)
sys.modules["boto3"] = boto3

path = Path(__file__).parents[1] / "lambdas" / "build_result.py"
spec = importlib.util.spec_from_file_location("build_result_test", path)
module = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(module)


def event(status: str) -> dict:
    return {"detail": {"build-id": "build-123", "build-status": status}}


def test_success_records_image_and_commit() -> None:
    codebuild.build = {
        "environment": {"environmentVariables": [{"name": "JOB_ID", "value": "job-123"}]},
        "exportedEnvironmentVariables": [
            {"name": "RESOLVED_COMMIT_SHA", "value": "abc123"},
            {"name": "IMAGE_URI", "value": "ecr.example/project:tag"},
        ],
    }
    table.update = None
    table.puts = []
    table.domain_exists = False
    module.handler(event("SUCCEEDED"), None)
    values = table.update["ExpressionAttributeValues"]
    assert values[":state"] == "IMAGE_READY"
    assert values[":commit"] == "abc123"
    project = next(item for item in table.puts if item["Item"]["entityKey"] == "PROJECT#project-123")
    domain = next(item for item in table.puts if item["Item"]["entityKey"] == "DOMAIN#project-123")
    assert project["Item"]["payload"]["imageUri"] == "ecr.example/project:tag"
    assert domain["ConditionExpression"] == "attribute_not_exists(entityKey)"
    assert domain["Item"]["payload"]["state"] == "DOMAIN_REQUIRED"
    assert len(domain["Item"]["payload"]["routeToken"]) >= 32


def test_successful_redeploy_never_reassigns_project_domain() -> None:
    table.puts = []
    table.domain_exists = False
    module.handler(event("SUCCEEDED"), None)
    first = next(item for item in table.puts if item["Item"]["entityKey"] == "DOMAIN#project-123")
    original = first["Item"]["payload"].copy()
    module.handler(event("SUCCEEDED"), None)
    domains = [item for item in table.puts if item["Item"]["entityKey"] == "DOMAIN#project-123"]
    assert len(domains) == 1
    assert domains[0]["Item"]["payload"] == original


def test_redeploy_during_recovery_window_cancels_retirement_without_rotation() -> None:
    from botocore.exceptions import ClientError

    class ExistingDomainTable:
        update: dict | None = None

        def get_item(self, **kwargs):
            return {"Item": {"payload": {"distributionId": "existing"}}}

        def put_item(self, **_: object) -> None:
            raise ClientError(
                {"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem"
            )

        def update_item(self, **kwargs: object) -> None:
            self.update = kwargs

    previous = module.table
    existing = ExistingDomainTable()
    module.table = existing
    try:
        module._ensure_project_domain("portfolio-123", "project-123")
    finally:
        module.table = previous
    assert existing.update["Key"] == {"entityKey": "DOMAIN#project-123"}
    assert existing.update["ExpressionAttributeValues"][":ready"] == "PROVISIONING"
    assert "routeToken" not in existing.update["UpdateExpression"]


def test_failure_records_safe_reason() -> None:
    codebuild.build = {
        "environment": {"environmentVariables": [{"name": "JOB_ID", "value": "job-123"}]}
    }
    table.update = None
    module.handler(event("FAILED"), None)
    values = table.update["ExpressionAttributeValues"]
    assert values[":state"] == "FAILED"
    assert values[":reason"] == "Container build ended with status FAILED"
