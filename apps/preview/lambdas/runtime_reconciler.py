import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import boto3
from coordination import serialized

dynamodb = boto3.resource("dynamodb")
ecs = boto3.client("ecs")
elbv2 = boto3.client("elbv2")
ssm = boto3.client("ssm")
table = dynamodb.Table(os.environ["PREVIEW_STATE_TABLE"])
cluster_arn = os.environ["PREVIEW_ECS_CLUSTER_ARN"]
policy_parameter = os.environ["PREVIEW_RUNTIME_POLICY_PARAMETER"]

RUNNING_STATES = {"STARTING", "HEALTH_CHECKING", "READY"}


@serialized
def handler(_event: dict[str, Any], _context: Any) -> None:
    now = datetime.now(timezone.utc)
    policy = json.loads(ssm.get_parameter(Name=policy_parameter)["Parameter"]["Value"])
    items = _scan_all()
    active_projects: set[tuple[str, str]] = set()
    routes: dict[str, dict[str, Any]] = {}

    for item in items:
        payload = item.get("payload", {})
        if item.get("entityType") == "VISITOR_SESSION":
            if _timestamp(payload["expiresAt"]) <= now:
                table.delete_item(Key={"entityKey": item["entityKey"]})
            elif payload.get("activeProjectId"):
                active_projects.add((payload["portfolioId"], payload["activeProjectId"]))
        elif item.get("entityType") == "RUNTIME_ROUTE":
            if not payload.get("cleaned"):
                routes[payload["taskArn"]] = payload

    idle_before = now - timedelta(minutes=int(policy["idleTimeoutMinutes"]))
    for route in routes.values():
        response = ecs.describe_tasks(cluster=cluster_arn, tasks=[route["taskArn"]])
        task = next(iter(response.get("tasks", [])), None)
        if not task:
            continue
        import ecs_task_state
        if task.get("lastStatus") == "STOPPED":
            current = table.get_item(Key={"entityKey": f"PREVIEW#{route['projectId']}"}, ConsistentRead=True).get("Item", {}).get("payload", {})
            ecs_task_state._remove_stopped_task(route, task, update_preview=current.get("taskArn") == route["taskArn"])
        elif task.get("lastStatus") == "RUNNING" and not route.get("listenerRuleArn"):
            current = table.get_item(Key={"entityKey": f"PREVIEW#{route['projectId']}"}, ConsistentRead=True).get("Item", {}).get("payload", {})
            if current.get("taskArn") == route["taskArn"]:
                ecs_task_state._attach_running_task(route, task)
    for item in items:
        if item.get("entityType") != "PREVIEW":
            continue
        preview = item.get("payload", {})
        if preview.get("state") not in RUNNING_STATES:
            continue
        task_arn = preview.get("taskArn")
        started_at = preview.get("startedAt")
        if (preview.get("state") in {"STARTING", "HEALTH_CHECKING"} and started_at
                and _timestamp(started_at) + timedelta(seconds=int(policy.get("startupTimeoutSeconds", 180))) < now):
            if task_arn:
                ecs.stop_task(cluster=cluster_arn, task=task_arn, reason="LiveFolio startup timeout")
            table.update_item(Key={"entityKey": item["entityKey"]},
                UpdateExpression="SET payload.#state = :state, payload.safeFailureReason = :reason",
                ExpressionAttributeNames={"#state": "state"},
                ExpressionAttributeValues={":state": "FAILED", ":reason": "Preview startup timed out"})
            continue
        if preview.get("state") == "HEALTH_CHECKING" and task_arn in routes:
            _promote_if_healthy(preview, routes[task_arn])
        last_use = preview.get("lastVisitedAt") or preview.get("startedAt")
        active_key = (preview.get("portfolioId"), preview.get("projectId"))
        if (
            task_arn
            and active_key not in active_projects
            and last_use
            and _timestamp(last_use) <= idle_before
        ):
            ecs.stop_task(cluster=cluster_arn, task=task_arn, reason="LiveFolio idle timeout")
            table.update_item(
                Key={"entityKey": item["entityKey"]},
                UpdateExpression="SET payload.#state = :state",
                ExpressionAttributeNames={"#state": "state"},
                ExpressionAttributeValues={":state": "STOPPING"},
            )


def _promote_if_healthy(preview: dict[str, Any], route: dict[str, Any]) -> None:
    target_group_arn = route.get("targetGroupArn")
    if not target_group_arn:
        return
    descriptions = elbv2.describe_target_health(TargetGroupArn=target_group_arn).get(
        "TargetHealthDescriptions", []
    )
    if any(item.get("TargetHealth", {}).get("State") == "healthy" for item in descriptions):
        table.update_item(
            Key={"entityKey": f"PREVIEW#{preview['projectId']}"},
            UpdateExpression="SET payload.#state = :state",
            ExpressionAttributeNames={"#state": "state"},
            ExpressionAttributeValues={":state": "READY"},
        )


def _scan_all() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    kwargs: dict[str, Any] = {}
    while True:
        response = table.scan(**kwargs)
        items.extend(response.get("Items", []))
        if "LastEvaluatedKey" not in response:
            return items
        kwargs["ExclusiveStartKey"] = response["LastEvaluatedKey"]


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
