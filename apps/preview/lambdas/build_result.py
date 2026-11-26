import os
import secrets
from hashlib import sha256
from datetime import datetime, timezone
from uuid import uuid4
from typing import Any

import boto3
from coordination import serialized
from botocore.exceptions import ClientError

codebuild = boto3.client("codebuild")
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["PREVIEW_STATE_TABLE"])

SUCCESS = "SUCCEEDED"
TERMINAL_FAILURES = {"FAILED", "FAULT", "STOPPED", "TIMED_OUT"}


@serialized
def handler(event: dict[str, Any], _context: Any) -> None:
    detail = event.get("detail", {})
    build_id = detail.get("build-id")
    status = detail.get("build-status")
    if not build_id or status not in {SUCCESS, *TERMINAL_FAILURES}:
        return

    builds = codebuild.batch_get_builds(ids=[build_id]).get("builds", [])
    if not builds:
        raise RuntimeError(f"CodeBuild build not found: {build_id}")
    build = builds[0]
    environment = {
        item["name"]: item.get("value", "")
        for item in build.get("environment", {}).get("environmentVariables", [])
    }
    job_id = environment.get("JOB_ID")
    if not job_id:
        raise RuntimeError("CodeBuild build is missing JOB_ID")

    if status == SUCCESS:
        job = table.get_item(
            Key={"entityKey": f"JOB#{job_id}"}, ConsistentRead=True
        ).get("Item", {}).get("payload", {})
        required = {
            "portfolioId",
            "projectId",
            "containerPort",
            "healthCheckPath",
            "environmentVariables",
            "secretNames",
            "createdAt",
        }
        missing = required.difference(job)
        if missing:
            raise RuntimeError(f"deployment job is missing runtime fields: {sorted(missing)}")
        exported = {
            item["name"]: item.get("value", "")
            for item in build.get("exportedEnvironmentVariables", [])
        }
        commit_sha = exported.get("RESOLVED_COMMIT_SHA")
        image_uri = exported.get("IMAGE_URI")
        if not commit_sha or not image_uri:
            raise RuntimeError("successful build is missing exported image metadata")
        table.update_item(
            Key={"entityKey": f"JOB#{job_id}"},
            UpdateExpression=(
                "SET payload.#state = :state, payload.commitSha = :commit, "
                "payload.imageUri = :image REMOVE payload.safeFailureReason"
            ),
            ExpressionAttributeNames={"#state": "state"},
            ExpressionAttributeValues={
                ":state": "IMAGE_READY",
                ":commit": commit_sha,
                ":image": image_uri,
            },
        )
        try:
            table.put_item(
                Item={
                    "entityKey": f"PROJECT#{job['projectId']}",
                    "entityType": "ACTIVE_PROJECT_DEPLOYMENT",
                    "payload": {
                        "portfolioId": job["portfolioId"],
                        "projectId": job["projectId"],
                        "jobId": job_id,
                        "commitSha": commit_sha,
                        "imageUri": image_uri,
                        "containerPort": job["containerPort"],
                        "healthCheckPath": job["healthCheckPath"],
                        "environmentVariables": job["environmentVariables"],
                        "secretNames": job["secretNames"],
                        "secretArn": job.get("secretArn"),
                        "secretVersionId": job.get("secretVersionId"),
                        "executionRoleArn": job.get("executionRoleArn"),
                        "createdAt": job["createdAt"],
                    },
                },
                ConditionExpression=(
                    "attribute_not_exists(entityKey) OR payload.createdAt <= :created_at"
                ),
                ExpressionAttributeValues={":created_at": job["createdAt"]},
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise
            return  # An older build cannot cancel retirement of a newer deployment.
        _ensure_project_domain(job["portfolioId"], job["projectId"])
    else:
        table.update_item(
            Key={"entityKey": f"JOB#{job_id}"},
            UpdateExpression="SET payload.#state = :state, payload.safeFailureReason = :reason",
            ExpressionAttributeNames={"#state": "state"},
            ExpressionAttributeValues={
                ":state": "FAILED",
                ":reason": f"Container build ended with status {status}",
            },
        )


def _ensure_project_domain(portfolio_id: str, project_id: str) -> None:
    try:
        table.put_item(
            Item={
                "entityKey": f"DOMAIN#{project_id}",
                "entityType": "PROJECT_DOMAIN",
                "payload": {
                    "projectId": project_id,
                    "portfolioId": portfolio_id,
                    "state": "DOMAIN_REQUIRED",
                    "routeToken": secrets.token_urlsafe(48),
                    "callerReference": f"lf-{sha256(f'{portfolio_id}/{project_id}'.encode()).hexdigest()[:32]}-{uuid4().hex}",
                    "distributionDomain": "pending.invalid",
                },
            },
            ConditionExpression="attribute_not_exists(entityKey)",
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
            raise
        # A successful redeploy during the seven-day recovery window cancels
        # retirement without rotating or reassigning the permanent domain.
        existing = table.get_item(Key={"entityKey": f"DOMAIN#{project_id}"}, ConsistentRead=True).get("Item", {}).get("payload", {})
        recovered_state = "PROVISIONING" if existing.get("distributionId") else "DOMAIN_REQUIRED"
        try:
            table.update_item(
                Key={"entityKey": f"DOMAIN#{project_id}"},
                UpdateExpression=(
                    "SET payload.#state = :ready REMOVE payload.retireAfter, "
                    "payload.safeFailureReason"
                ),
                ConditionExpression="payload.#state = :retirement_requested AND payload.retireAfter > :now",
                ExpressionAttributeNames={"#state": "state"},
                ExpressionAttributeValues={
                    ":ready": recovered_state,
                    ":retirement_requested": "RETIREMENT_REQUESTED",
                    ":now": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                },
            )
        except ClientError as recovery_error:
            if recovery_error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise
