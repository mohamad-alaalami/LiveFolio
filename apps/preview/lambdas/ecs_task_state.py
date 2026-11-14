import hashlib
import os
from typing import Any

import boto3
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb")
elbv2 = boto3.client("elbv2")
table = dynamodb.Table(os.environ["PREVIEW_STATE_TABLE"])
listener_arn = os.environ["PREVIEW_HTTP_LISTENER_ARN"]
vpc_id = os.environ["PREVIEW_VPC_ID"]


def handler(event: dict[str, Any], _context: Any) -> None:
    detail = event.get("detail", {})
    task_arn = detail.get("taskArn")
    last_status = detail.get("lastStatus")
    if not task_arn or last_status not in {"RUNNING", "STOPPED"}:
        return
    item = table.get_item(Key={"entityKey": f"TASK#{task_arn}"}, ConsistentRead=True).get("Item")
    if not item:
        raise RuntimeError("runtime route record is not available yet")
    route = item["payload"]
    if last_status == "RUNNING":
        _attach_running_task(route, detail)
    else:
        _remove_stopped_task(route, detail)


def _attach_running_task(route: dict[str, Any], detail: dict[str, Any]) -> None:
    if route.get("targetGroupArn") and route.get("listenerRuleArn"):
        return
    private_ip = _private_ip(detail)
    digest = hashlib.sha256(route["previewSessionId"].encode()).hexdigest()
    target_group = elbv2.create_target_group(
        Name=f"lf-{digest[:20]}",
        Protocol="HTTP",
        Port=int(route["containerPort"]),
        VpcId=vpc_id,
        TargetType="ip",
        HealthCheckEnabled=True,
        HealthCheckProtocol="HTTP",
        HealthCheckPath=route["healthCheckPath"],
        Matcher={"HttpCode": "200-399"},
    )["TargetGroups"][0]
    target_group_arn = target_group["TargetGroupArn"]
    try:
        elbv2.register_targets(
            TargetGroupArn=target_group_arn,
            Targets=[{"Id": private_ip, "Port": int(route["containerPort"])}],
        )
        rule_arn = _create_rule(route["slotId"], target_group_arn, digest)
    except Exception:
        elbv2.delete_target_group(TargetGroupArn=target_group_arn)
        raise

    table.update_item(
        Key={"entityKey": f"TASK#{route['taskArn']}"},
        UpdateExpression=(
            "SET payload.targetGroupArn = :target_group, "
            "payload.listenerRuleArn = :listener_rule"
        ),
        ExpressionAttributeValues={
            ":target_group": target_group_arn,
            ":listener_rule": rule_arn,
        },
    )
    table.update_item(
        Key={"entityKey": f"PREVIEW#{route['projectId']}"},
        UpdateExpression="SET payload.#state = :state, payload.previewUrl = :url",
        ExpressionAttributeNames={"#state": "state"},
        ExpressionAttributeValues={
            ":state": "HEALTH_CHECKING",
            ":url": f"https://{route['distributionDomain']}",
        },
    )


def _remove_stopped_task(route: dict[str, Any], detail: dict[str, Any]) -> None:
    if route.get("listenerRuleArn"):
        _ignore_not_found(elbv2.delete_rule, RuleArn=route["listenerRuleArn"])
    if route.get("targetGroupArn"):
        _ignore_not_found(elbv2.delete_target_group, TargetGroupArn=route["targetGroupArn"])
    table.update_item(
        Key={"entityKey": f"PREVIEW#{route['projectId']}"},
        UpdateExpression="SET payload.#state = :state, payload.safeFailureReason = :reason",
        ExpressionAttributeNames={"#state": "state"},
        ExpressionAttributeValues={
            ":state": "STOPPED",
            ":reason": detail.get("stoppedReason", "ECS task stopped"),
        },
    )
    try:
        table.update_item(
            Key={"entityKey": f"SLOT#{route['slotId']}"},
            UpdateExpression="REMOVE payload.ownerSessionId, payload.portfolioId, payload.projectId",
            ConditionExpression="payload.ownerSessionId = :owner",
            ExpressionAttributeValues={":owner": route["previewSessionId"]},
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
            raise


def _create_rule(slot_id: str, target_group_arn: str, digest: str) -> str:
    initial = 1000 + (int(digest[:8], 16) % 48000)
    for offset in range(50):
        priority = 1000 + ((initial - 1000 + offset) % 48000)
        try:
            response = elbv2.create_rule(
                ListenerArn=listener_arn,
                Priority=priority,
                Conditions=[
                    {
                        "Field": "http-header",
                        "HttpHeaderConfig": {
                            "HttpHeaderName": "X-Livefolio-Slot",
                            "Values": [slot_id],
                        },
                    }
                ],
                Actions=[{"Type": "forward", "TargetGroupArn": target_group_arn}],
                Tags=[{"Key": "ManagedBy", "Value": "LiveFolioPreviewRuntime"}],
            )
            return response["Rules"][0]["RuleArn"]
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") != "PriorityInUse":
                raise
    raise RuntimeError("no ALB listener-rule priority available")


def _private_ip(detail: dict[str, Any]) -> str:
    for attachment in detail.get("attachments", []):
        for entry in attachment.get("details", []):
            if entry.get("name") == "privateIPv4Address" and entry.get("value"):
                return str(entry["value"])
    raise RuntimeError("RUNNING task event is missing private IPv4 address")


def _ignore_not_found(operation: Any, **kwargs: str) -> None:
    try:
        operation(**kwargs)
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") not in {
            "ListenerRuleNotFound",
            "TargetGroupNotFound",
        }:
            raise
