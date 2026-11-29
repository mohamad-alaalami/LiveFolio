import hashlib
import json
import os
from typing import Any

import boto3
from coordination import serialized

codebuild = boto3.client("codebuild")
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["PREVIEW_STATE_TABLE"])
project_name = os.environ["CODEBUILD_PROJECT_NAME"]

REQUIRED_FIELDS = {
    "jobId",
    "requestId",
    "portfolioDeploymentId",
    "portfolioId",
    "projectId",
    "repositoryUrl",
    "revision",
    "dockerfilePath",
}


def handler(event: dict[str, Any], _context: Any) -> dict[str, list[dict[str, str]]]:
    failures: list[dict[str, str]] = []
    for record in event.get("Records", []):
        try:
            process_record(record)
        except Exception:
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}


def process_record(record: dict[str, Any]) -> None:
    from coordination import state_lock
    with state_lock():
        _process_record(record)


def _process_record(record: dict[str, Any]) -> None:
    message = json.loads(record["body"])
    missing = REQUIRED_FIELDS.difference(message)
    if missing:
        raise ValueError(f"deployment message missing fields: {sorted(missing)}")
    if not str(message["repositoryUrl"]).startswith("https://github.com/"):
        raise ValueError("only HTTPS GitHub repositories are supported")
    dockerfile_path = str(message["dockerfilePath"])
    normalized_path = dockerfile_path.replace("\\", "/")
    if normalized_path.startswith("/") or ".." in normalized_path.split("/"):
        raise ValueError("Dockerfile path must stay inside the repository")

    job_id = str(message["jobId"])
    current = table.get_item(
        Key={"entityKey": f"JOB#{job_id}"}, ConsistentRead=True
    ).get("Item", {}).get("payload", {})
    if current.get("codebuildBuildId") or current.get("state") in {"IMAGE_READY", "FAILED"}:
        return

    recovered = None
    if current.get("buildLaunchAttempted"):
        # CodeBuild's idempotency token expires after five minutes. Search job
        # metadata before retrying a start after a lost response/state update.
        token = None
        while True:
            page = codebuild.list_builds_for_project(projectName=project_name, sortOrder="DESCENDING", **({"nextToken": token} if token else {}))
            ids = page.get("ids", [])
            if ids:
                builds = codebuild.batch_get_builds(ids=ids[:100]).get("builds", [])
                for build in builds:
                    variables = {item["name"]: item.get("value") for item in build.get("environment", {}).get("environmentVariables", [])}
                    if variables.get("JOB_ID") == job_id:
                        recovered = build["id"]
                        break
            token = page.get("nextToken")
            if recovered or not token:
                break

    table.update_item(Key={"entityKey": f"JOB#{job_id}"},
        UpdateExpression="SET payload.buildLaunchAttempted = :attempted",
        ExpressionAttributeValues={":attempted": True})

    image_tag = _image_tag(str(message["projectId"]), job_id)
    response = {"build": {"id": recovered}} if recovered else codebuild.start_build(
        projectName=project_name,
        idempotencyToken=hashlib.sha256(job_id.encode()).hexdigest(),
        environmentVariablesOverride=[
            _variable("JOB_ID", job_id),
            _variable("PROJECT_ID", str(message["projectId"])),
            _variable("PORTFOLIO_ID", str(message["portfolioId"])),
            _variable("PORTFOLIO_DEPLOYMENT_ID", str(message["portfolioDeploymentId"])),
            _variable("REPOSITORY_URL", str(message["repositoryUrl"])),
            _variable("SOURCE_REVISION", str(message["revision"])),
            _variable("DOCKERFILE_PATH", dockerfile_path),
            _variable("IMAGE_TAG", image_tag),
            *([_variable("GITHUB_TOKEN_SECRET_NAME", str(message["githubTokenSecretName"]))]
              if message.get("githubTokenSecretName") else []),
        ],
    )
    build_id = response["build"]["id"]
    table.update_item(
        Key={"entityKey": f"JOB#{job_id}"},
        UpdateExpression=(
            "SET payload.#state = :state, payload.codebuildBuildId = :build_id, "
            "payload.imageTag = :image_tag"
        ),
        ExpressionAttributeNames={"#state": "state"},
        ExpressionAttributeValues={
            ":state": "BUILDING",
            ":build_id": build_id,
            ":image_tag": image_tag,
        },
    )


def _variable(name: str, value: str) -> dict[str, str]:
    return {"name": name, "value": value, "type": "PLAINTEXT"}


def _image_tag(project_id: str, job_id: str) -> str:
    digest = hashlib.sha256(job_id.encode()).hexdigest()[:16]
    safe_project = "".join(c.lower() if c.isalnum() else "-" for c in project_id)[:80]
    return f"project-{safe_project}-{digest}"
