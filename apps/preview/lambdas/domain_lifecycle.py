import os
import hashlib
from datetime import datetime, timezone
from typing import Any

import boto3
from coordination import serialized
from botocore.exceptions import ClientError

cloudfront = boto3.client("cloudfront")
cloudwatch = boto3.client("cloudwatch")
table = boto3.resource("dynamodb").Table(os.environ["PREVIEW_STATE_TABLE"])

ALB_DNS_NAME = os.environ["PREVIEW_ALB_DNS_NAME"]
CACHE_POLICY_ID = os.environ["CLOUDFRONT_CACHE_POLICY_ID"]
ORIGIN_REQUEST_POLICY_ID = os.environ["CLOUDFRONT_ORIGIN_REQUEST_POLICY_ID"]
WARN_AT = int(os.getenv("DOMAIN_WARN_AT", "400"))
STOP_AT = int(os.getenv("DOMAIN_STOP_AT", "450"))
ENVIRONMENT = os.getenv("ENVIRONMENT", "dev")
MAX_CREATIONS_PER_RUN = int(os.getenv("MAX_DOMAIN_CREATIONS_PER_RUN", "2"))


@serialized
def handler(_event: dict[str, Any], _context: Any) -> None:
    count = _distribution_count()
    cloudwatch.put_metric_data(
        Namespace="LiveFolio/Previews",
        MetricData=[{"MetricName": "ProjectDomainCount", "Value": count, "Unit": "Count"}],
    )
    created = 0
    candidates = sorted([item for item in _domain_items() if item["payload"]["state"] != "READY"
                         and not item["payload"].get("resourcesRetired")], key=lambda item: item["payload"]["projectId"])
    cursor = table.get_item(Key={"entityKey": "CURSOR#DOMAINS"}, ConsistentRead=True).get("Item", {}).get("lastProject", "")
    candidates = [item for item in candidates if item["payload"]["projectId"] > cursor] + [item for item in candidates if item["payload"]["projectId"] <= cursor]
    for item in candidates[:20]:
        if _reconcile(item["payload"], count, allow_create=created < MAX_CREATIONS_PER_RUN):
            count += 1
            created += 1
        table.put_item(Item={"entityKey": "CURSOR#DOMAINS", "lastProject": item["payload"]["projectId"]})


def _domain_items() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    kwargs: dict[str, Any] = {
        "FilterExpression": "entityType = :kind",
        "ExpressionAttributeValues": {":kind": "PROJECT_DOMAIN"},
    }
    while True:
        response = table.scan(**kwargs)
        items.extend(response.get("Items", []))
        if "LastEvaluatedKey" not in response:
            return items
        kwargs["ExclusiveStartKey"] = response["LastEvaluatedKey"]


def _distribution_count() -> int:
    count = 0
    marker = None
    while True:
        kwargs = {"Marker": marker} if marker else {}
        result = cloudfront.list_distributions(**kwargs).get("DistributionList", {})
        count += int(result.get("Quantity", 0))
        if not result.get("IsTruncated"):
            return count
        marker = result["NextMarker"]


def _reconcile(domain: dict[str, Any], count: int, allow_create: bool = True) -> bool:
    state = domain["state"]
    try:
        if state == "CLEANUP_FAILED" and domain.get("retireAfter"):
            deadline = datetime.fromisoformat(domain["retireAfter"].replace("Z", "+00:00"))
            if deadline > datetime.now(timezone.utc):
                return False
        if state in {"DOMAIN_REQUIRED", "PROVISION_FAILED", "CAPACITY_BLOCKED", "CREATING"}:
            if not allow_create:
                return False
            return _ensure_distribution(domain, count)
        elif state == "PROVISIONING":
            _poll_provisioning(domain)
        elif state == "RETIREMENT_REQUESTED":
            _begin_retirement_if_due(domain)
        elif state in {"DISABLING", "CLEANUP_FAILED"}:
            if not domain.get("distributionId"):
                _begin_retirement_if_due(domain)
            else:
                _finish_retirement(domain)
        elif state == "DELETED" and not domain.get("resourcesRetired"):
            _retire_project_resources(domain)
    except Exception as error:
        failure_state = "DELETED" if state == "DELETED" else "CLEANUP_FAILED" if state in {
            "RETIREMENT_REQUESTED", "DISABLING", "CLEANUP_FAILED"
        } else "PROVISION_FAILED"
        _update(domain["projectId"], state=failure_state, safeFailureReason=_safe_error(error))
    return False


def _ensure_distribution(domain: dict[str, Any], count: int) -> bool:
    existing = _find_distribution(domain["callerReference"])
    if existing:
        _update(
            domain["projectId"], state="PROVISIONING",
            distributionId=existing["Id"], distributionDomain=existing["DomainName"],
            safeFailureReason=None,
        )
        return False
    count = max(count, _distribution_count())
    if count >= STOP_AT:
        _update(
            domain["projectId"], state="CAPACITY_BLOCKED",
            safeFailureReason=f"CloudFront application limit reached ({count}/{STOP_AT})",
        )
        return False
    _update(domain["projectId"], state="CREATING", safeFailureReason=None)
    result = cloudfront.create_distribution_with_tags(
        DistributionConfigWithTags={
            "DistributionConfig": _distribution_config(domain),
            "Tags": _distribution_tags(domain),
        }
    )["Distribution"]
    _update(
        domain["projectId"], state="PROVISIONING",
        distributionId=result["Id"], distributionDomain=result["DomainName"],
        safeFailureReason=None,
    )
    return True


def _distribution_config(domain: dict[str, Any]) -> dict[str, Any]:
    return {
        "CallerReference": domain["callerReference"],
        "Comment": f"livefolio-domain:{domain['callerReference']}",
        "Enabled": True,
        "IsIPV6Enabled": True,
        "PriceClass": "PriceClass_100",
        "Origins": {
            "Quantity": 1,
            "Items": [{
                "Id": "preview-alb", "DomainName": ALB_DNS_NAME,
                "CustomHeaders": {"Quantity": 1, "Items": [{
                    "HeaderName": "X-Livefolio-Route", "HeaderValue": domain["routeToken"]
                }]},
                "CustomOriginConfig": {
                    "HTTPPort": 80, "HTTPSPort": 443,
                    "OriginProtocolPolicy": "http-only",
                    "OriginSslProtocols": {"Quantity": 1, "Items": ["TLSv1.2"]},
                    "OriginReadTimeout": 30, "OriginKeepaliveTimeout": 5,
                },
                "ConnectionAttempts": 3, "ConnectionTimeout": 10,
            }],
        },
        "DefaultCacheBehavior": {
            "TargetOriginId": "preview-alb", "ViewerProtocolPolicy": "redirect-to-https",
            "AllowedMethods": {"Quantity": 7, "Items": ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"],
                               "CachedMethods": {"Quantity": 3, "Items": ["GET", "HEAD", "OPTIONS"]}},
            "Compress": True, "CachePolicyId": CACHE_POLICY_ID,
            "OriginRequestPolicyId": ORIGIN_REQUEST_POLICY_ID,
            "SmoothStreaming": False, "FieldLevelEncryptionId": "",
            "TrustedSigners": {"Enabled": False, "Quantity": 0},
            "TrustedKeyGroups": {"Enabled": False, "Quantity": 0},
        },
        "CacheBehaviors": {"Quantity": 0}, "CustomErrorResponses": {"Quantity": 0},
        "Restrictions": {"GeoRestriction": {"RestrictionType": "none", "Quantity": 0}},
        "ViewerCertificate": {"CloudFrontDefaultCertificate": True, "MinimumProtocolVersion": "TLSv1.2_2021"},
        "HttpVersion": "http2and3", "DefaultRootObject": "", "Aliases": {"Quantity": 0},
        "Logging": {"Enabled": False, "IncludeCookies": False, "Bucket": "", "Prefix": ""},
        "WebACLId": "", "OriginGroups": {"Quantity": 0},
    }


def _find_distribution(caller_reference: str) -> dict[str, Any] | None:
    marker = None
    while True:
        kwargs = {"Marker": marker} if marker else {}
        result = cloudfront.list_distributions(**kwargs).get("DistributionList", {})
        for item in result.get("Items", []):
            if item.get("Comment", "").endswith(f":{caller_reference}"):
                return item
        if not result.get("IsTruncated"):
            return None
        marker = result["NextMarker"]


def _poll_provisioning(domain: dict[str, Any]) -> None:
    result = cloudfront.get_distribution(Id=domain["distributionId"])["Distribution"]
    if result["Status"] == "Deployed" and result["DistributionConfig"]["Enabled"]:
        _update(
            domain["projectId"], state="READY", distributionDomain=result["DomainName"],
            etag=None, safeFailureReason=None,
        )


def _begin_retirement_if_due(domain: dict[str, Any]) -> None:
    retire_after = datetime.fromisoformat(domain["retireAfter"].replace("Z", "+00:00"))
    if retire_after > datetime.now(timezone.utc):
        return
    if not _stop_project_tasks(domain):
        return
    if not domain.get("distributionId"):
        existing = _find_distribution(domain["callerReference"])
        if existing:
            _update(domain["projectId"], distributionId=existing["Id"], distributionDomain=existing["DomainName"])
            return
        _update(domain["projectId"], state="DELETED", safeFailureReason=None)
        return
    response = cloudfront.get_distribution_config(Id=domain["distributionId"])
    config = response["DistributionConfig"]
    config["Enabled"] = False
    updated = cloudfront.update_distribution(
        Id=domain["distributionId"], IfMatch=response["ETag"], DistributionConfig=config
    )
    _update(domain["projectId"], state="DISABLING", etag=updated.get("ETag"), safeFailureReason=None)


def _finish_retirement(domain: dict[str, Any]) -> None:
    try:
        distribution = cloudfront.get_distribution(Id=domain["distributionId"])["Distribution"]
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "NoSuchDistribution":
            _update(domain["projectId"], state="DELETED", safeFailureReason=None)
            return
        raise
    if distribution["Status"] != "Deployed":
        return
    response = cloudfront.get_distribution_config(Id=domain["distributionId"])
    if response["DistributionConfig"]["Enabled"]:
        response["DistributionConfig"]["Enabled"] = False
        cloudfront.update_distribution(
            Id=domain["distributionId"], IfMatch=response["ETag"],
            DistributionConfig=response["DistributionConfig"],
        )
        _update(domain["projectId"], state="DISABLING", safeFailureReason=None)
        return
    cloudfront.delete_distribution(Id=domain["distributionId"], IfMatch=response["ETag"])
    _update(domain["projectId"], state="DELETED", safeFailureReason=None)


def _distribution_tags(domain: dict[str, Any]) -> dict[str, Any]:
    return {
        "Items": [
            {"Key": "Project", "Value": "livefolio"},
            {"Key": "Environment", "Value": ENVIRONMENT},
            {"Key": "Workstream", "Value": "Previews"},
            {"Key": "ManagedBy", "Value": "DomainLifecycle"},
            {"Key": "ProjectId", "Value": domain["projectId"]},
            {"Key": "PortfolioId", "Value": domain["portfolioId"]},
        ]
    }


def _update(project_id: str, **values: Any) -> None:
    names = {f"#k{i}": key for i, key in enumerate(values)}
    expressions = {f":v{i}": value for i, value in enumerate(values.values())}
    table.update_item(
        Key={"entityKey": f"DOMAIN#{project_id}"},
        UpdateExpression="SET " + ", ".join(
            f"payload.{name} = :v{i}" for i, name in enumerate(names)
        ),
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=expressions,
    )


def _safe_error(error: Exception) -> str:
    if isinstance(error, ClientError):
        return error.response.get("Error", {}).get("Code", "AWS service error")[:160]
    return error.__class__.__name__[:160]


def _stop_project_tasks(domain):
    cluster = os.getenv("PREVIEW_ECS_CLUSTER_ARN")
    if not cluster:
        return True
    client = boto3.client("ecs")
    tasks = client.list_tasks(cluster=cluster, family=f"{os.environ['PREVIEW_TASK_FAMILY_PREFIX']}-{domain['projectId']}"[:255]).get("taskArns", [])
    for task in tasks:
        client.stop_task(cluster=cluster, task=task, reason="Project retirement")
    return not tasks


def _retire_project_resources(domain):
    item = table.get_item(Key={"entityKey": f"SECRETS#{domain['projectId']}"}, ConsistentRead=True).get("Item", {}).get("payload")
    if item:
        try:
            boto3.client("secretsmanager").delete_secret(SecretId=item["secretArn"], RecoveryWindowInDays=7)
        except ClientError as error:
            if error.response["Error"]["Code"] == "InvalidRequestException":
                status = boto3.client("secretsmanager").describe_secret(SecretId=item["secretArn"])
                if not status.get("DeletedDate"):
                    raise
            elif error.response["Error"]["Code"] != "ResourceNotFoundException":
                raise
        role = "lf-preview-" + hashlib.sha256(domain["projectId"].encode()).hexdigest()[:32]
        iam = boto3.client("iam")
        for operation, kwargs in [(iam.delete_role_policy, {"RoleName": role, "PolicyName": "project-runtime-execution"}),
                                  (iam.delete_role_permissions_boundary, {"RoleName": role}),
                                  (iam.delete_role, {"RoleName": role})]:
            try:
                operation(**kwargs)
            except ClientError as error:
                if error.response["Error"]["Code"] != "NoSuchEntity":
                    raise
    _update(domain["projectId"], resourcesRetired=True, safeFailureReason=None)
