import importlib.util
import os
import sys
import types
from pathlib import Path

os.environ.setdefault("PREVIEW_STATE_TABLE", "table")
os.environ.setdefault("CODEBUILD_PROJECT_NAME", "project")


class Table:
    payload: dict = {}
    update: dict | None = None

    def get_item(self, **_: object) -> dict:
        return {"Item": {"payload": self.payload}} if self.payload else {}

    def update_item(self, **kwargs: object) -> None:
        self.update = kwargs


class CodeBuild:
    calls: list[dict] = []

    def start_build(self, **kwargs: object) -> dict:
        self.calls.append(kwargs)
        return {"build": {"id": "build-123"}}


table = Table()
codebuild = CodeBuild()
boto3 = types.SimpleNamespace(
    client=lambda _: codebuild,
    resource=lambda _: types.SimpleNamespace(Table=lambda _: table),
)
sys.modules["boto3"] = boto3

path = Path(__file__).parents[1] / "lambdas" / "deployment_worker.py"
spec = importlib.util.spec_from_file_location("deployment_worker_test", path)
module = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(module)


def message() -> dict:
    return {
        "jobId": "job-123",
        "requestId": "request-123",
        "portfolioDeploymentId": "portfolio-deployment-100",
        "portfolioId": "portfolio-123",
        "projectId": "project-123",
        "repositoryUrl": "https://github.com/example/project",
        "revision": "main",
        "dockerfilePath": "Dockerfile",
    }


def test_starts_codebuild_and_records_build(monkeypatch) -> None:
    import json

    table.payload = {}
    table.update = None
    codebuild.calls.clear()
    record = {"messageId": "message-1", "body": json.dumps(message())}
    assert module.handler({"Records": [record]}, None) == {"batchItemFailures": []}
    assert codebuild.calls[0]["projectName"] == "project"
    assert table.update["ExpressionAttributeValues"][":state"] == "BUILDING"


def test_duplicate_delivery_does_not_start_another_build() -> None:
    import json

    table.payload = {"codebuildBuildId": "existing-build"}
    codebuild.calls.clear()
    record = {"messageId": "message-1", "body": json.dumps(message())}
    module.handler({"Records": [record]}, None)
    assert codebuild.calls == []


def test_invalid_message_is_reported_for_retry() -> None:
    record = {"messageId": "bad-message", "body": "{}"}
    assert module.handler({"Records": [record]}, None) == {
        "batchItemFailures": [{"itemIdentifier": "bad-message"}]
    }
