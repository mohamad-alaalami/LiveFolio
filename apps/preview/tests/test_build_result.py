import importlib.util
import os
import sys
import types
from pathlib import Path

os.environ.setdefault("PREVIEW_STATE_TABLE", "table")


class Table:
    update: dict | None = None

    def update_item(self, **kwargs: object) -> None:
        self.update = kwargs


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
    module.handler(event("SUCCEEDED"), None)
    values = table.update["ExpressionAttributeValues"]
    assert values[":state"] == "IMAGE_READY"
    assert values[":commit"] == "abc123"


def test_failure_records_safe_reason() -> None:
    codebuild.build = {
        "environment": {"environmentVariables": [{"name": "JOB_ID", "value": "job-123"}]}
    }
    table.update = None
    module.handler(event("FAILED"), None)
    values = table.update["ExpressionAttributeValues"]
    assert values[":state"] == "FAILED"
    assert values[":reason"] == "Container build ended with status FAILED"
