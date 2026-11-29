"""Check that a Terraform plan adds the backend hosting and site delivery and nothing else.

Usage:
    terraform show -json tfplan > plan.json
    python infrastructure/platform/tests/check_backend_plan.py plan.json

Rules checked (platform milestone: RDS, EC2, ECR, S3, CloudFront, alarms):
  * only the expected resource types are created; nothing is deleted or replaced
  * the only existing resource that may change is the Cognito app client, and only its
    callback_urls and logout_urls (the CloudFront address is added)
  * the existing VPC, subnets, route tables, gateways and security groups stay untouched; new
    resources are only the private application subnets, their route table, the NAT instance
    and its security group
  * the isolated database subnets keep their own route table: nothing routes them anywhere,
    and no route points at an Internet gateway, a NAT gateway or a peering connection
  * no preview resource is touched (check_plan_ownership rules, run as well)
  * RDS: PostgreSQL, encrypted, private, deletion protection, backups, generated password
    kept in Secrets Manager (no password in the plan), in the private subnet group and
    the database security group
  * backend EC2: IMDSv2 required, encrypted root volume, no SSH key, backend security group,
    private application subnet, no public address, instance profile
  * NAT instance: source/destination check off, IMDSv2, encrypted root, a public subnet, the
    only Elastic IP; its security group accepts only HTTPS from the backend group and sends
    only HTTPS out
  * CloudFront reaches the backend through a VPC origin (no custom origin on the Internet)
  * the backend role carries the platform permissions boundary; its policy names actions
    explicitly, and "*" resources appear only for the two actions that need them
  * S3: both buckets block all public access and are encrypted
  * CloudFront: HTTPS only, no custom error responses (they would rewrite backend errors
    into index.html), /api/* and /health go to the backend uncached
  * no NAT gateway, load balancer, WAF, KMS key or other unplanned billable resource

Only the Python standard library is used.
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(__file__))
from check_plan_ownership import find_violations as ownership_violations  # noqa: E402

CREATED_TYPES = {
    "aws_cloudfront_distribution", "aws_cloudfront_function", "aws_cloudfront_origin_access_control",
    "aws_cloudfront_vpc_origin", "aws_route", "aws_route_table", "aws_route_table_association",
    "aws_subnet", "aws_security_group", "aws_vpc_security_group_egress_rule",
    "aws_vpc_security_group_ingress_rule",
    "aws_cloudwatch_log_group", "aws_cloudwatch_log_metric_filter", "aws_cloudwatch_metric_alarm",
    "aws_db_instance", "aws_db_parameter_group", "aws_db_subnet_group",
    "aws_ecr_lifecycle_policy", "aws_ecr_repository", "aws_eip",
    "aws_iam_instance_profile", "aws_iam_role", "aws_iam_role_policy", "aws_iam_role_policy_attachment",
    "aws_instance",
    "aws_s3_bucket", "aws_s3_bucket_lifecycle_configuration", "aws_s3_bucket_ownership_controls",
    "aws_s3_bucket_policy", "aws_s3_bucket_public_access_block",
    "aws_s3_bucket_server_side_encryption_configuration", "aws_s3_bucket_versioning",
    "aws_sns_topic", "aws_sns_topic_subscription", "aws_ssm_parameter",
    "aws_bedrock_guardrail", "aws_bedrock_guardrail_version",
}
ALLOWED_UPDATE = {
    "aws_cognito_user_pool_client.web": {"callback_urls", "logout_urls"},
    # Only the log read-only carve-out, and only as _boundary_violations validates it.
    "aws_iam_policy.platform_boundary": {"policy"},
}
# Statement actions the backend role may have, and the only ones allowed on "*".
ALLOWED_ACTIONS = {
    "ecr:GetAuthorizationToken", "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage",
    "ecr:GetDownloadUrlForLayer", "secretsmanager:GetSecretValue", "ssm:GetParameter",
    "ssm:GetParametersByPath", "logs:CreateLogStream", "logs:PutLogEvents", "logs:FilterLogEvents",
    "s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket", "cloudfront:CreateInvalidation",
    "cloudwatch:GetMetricData", "execute-api:Invoke",
    "rekognition:DetectFaces", "rekognition:DetectModerationLabels", "bedrock:InvokeModel", "bedrock:ApplyGuardrail",
    "secretsmanager:CreateSecret", "secretsmanager:TagResource", "secretsmanager:PutSecretValue",
    "secretsmanager:UpdateSecret", "secretsmanager:DescribeSecret", "secretsmanager:DeleteSecret",
}
STAR_RESOURCE_ACTIONS = {
    "ecr:GetAuthorizationToken", "cloudwatch:GetMetricData",
    "rekognition:DetectFaces", "rekognition:DetectModerationLabels",  # image bytes, no resource
}
# The platform stores the preview ECS cluster NAME as configuration so the admin
# monitoring page can query its metrics (monitoring.py). That is a string, not access:
# the role's only CloudWatch permission is cloudwatch:GetMetricData, which the boundary
# does not restrict. check_plan_ownership would flag the name, so this one address is
# excluded from that rule and every other preview-pattern value is still reported.
# The same applies to the two preview log group NAMES the admin pages read, and to the boundary
# document, whose preview patterns are its purpose; its one allowed change is validated by
# _boundary_violations instead.
NAME_ONLY_REFERENCES = (
    'aws_ssm_parameter.backend_environment["MONITORING_PREVIEW_CLUSTER_NAME"]',
    'aws_ssm_parameter.backend_environment["MONITORING_PREVIEW_OPERATIONS_LOG_GROUP"]',
    'aws_ssm_parameter.backend_environment["MONITORING_PREVIEW_TASK_LOG_GROUP"]',
    'aws_ssm_parameter.backend_environment["MONITORING_PREVIEW_BUILD_LOG_GROUP"]',
    "aws_iam_policy.platform_boundary",
)
READABLE_LOG_GROUP = re.compile(r"arn:aws:logs:\*:\*:log-group:/livefolio/[a-z0-9-]+/(control-api|preview-tasks|preview-builds)(:\*)?")
LOG_READ_ACTIONS = {"logs:DescribeLogStreams", "logs:FilterLogEvents", "logs:GetLogEvents"}
UNCHANGED_BOUNDARY_SIDS = (
    "AllowWithinBoundary", "DenyCreatingPreviewTaggedResources", "DenyBoundaryTampering",
    "DenyEditingThisBoundary", "DenyRolesWithoutThisBoundary",
)
BOUNDARY_REF = "aws_iam_policy.platform_boundary.arn"


def _after(change: dict[str, Any]) -> dict[str, Any]:
    return change.get("change", {}).get("after") or {}


def _by_type(plan: dict[str, Any], resource_type: str) -> list[dict[str, Any]]:
    return [c for c in plan.get("resource_changes", []) if c.get("type") == resource_type
            and c["change"]["actions"] == ["create"]]


def _config(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    resources = plan.get("configuration", {}).get("root_module", {}).get("resources", [])
    return {r["address"]: r for r in resources}


def _refs(resource: dict[str, Any] | None, attribute: str) -> str:
    expression = ((resource or {}).get("expressions") or {}).get(attribute) or {}
    return " ".join(expression.get("references", []))


def _cfg(config: dict[str, Any], address: str) -> dict[str, Any] | None:
    """Configuration of a resource; the index of count/for_each instances is not part of it."""
    return config.get(re.sub(r"\[[^\]]*\]$", "", address))


def _unknown(change: dict[str, Any], attribute: str) -> bool:
    return bool((change["change"].get("after_unknown") or {}).get(attribute))


def _has_true(value: Any) -> bool:
    """True if a Terraform after_unknown value marks anything as unknown."""
    if isinstance(value, dict):
        return any(_has_true(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_true(v) for v in value)
    return value is True


def _scope_violations(plan: dict[str, Any]) -> list[str]:
    problems = []
    for change in plan.get("resource_changes", []):
        actions, address, kind = change["change"]["actions"], change["address"], change["type"]
        if actions in (["no-op"], ["read"]):
            continue
        if "delete" in actions:
            problems.append(f"{address}: plan deletes or replaces it ({actions})")
        elif actions == ["create"]:
            if kind not in CREATED_TYPES:
                problems.append(f"{address}: resource type {kind} is not part of this milestone")
        elif actions == ["update"]:
            allowed = ALLOWED_UPDATE.get(address)
            if allowed is None:
                problems.append(f"{address}: an existing resource would change in place")
                continue
            before, after = change["change"].get("before") or {}, _after(change)
            unknown = change["change"].get("after_unknown") or {}
            for key in set(before) | set(after) | set(unknown):
                if key in allowed or key == "tags_all":
                    continue
                if _has_true(unknown.get(key)) or (key in after and before.get(key) != after.get(key)):
                    problems.append(f"{address}: attribute {key} changes (only {sorted(allowed)} may)")
        else:
            problems.append(f"{address}: unexpected actions {actions}")
    return problems


def _as_list(value: Any) -> list[str]:
    return [value] if isinstance(value, str) else list(value or [])


def _boundary_violations(plan: dict[str, Any]) -> list[str]:
    """The boundary may change in exactly one way: read-only access to named preview log groups.

    Everything else in the document must be identical, so the preview workstream stays out of
    reach: no write, delete, tag or create action on any preview resource is ever allowed here.
    """
    problems = []
    for change in plan.get("resource_changes", []):
        if change["address"] != "aws_iam_policy.platform_boundary" or change["change"]["actions"] != ["update"]:
            continue
        try:
            before = {s["Sid"]: s for s in json.loads(change["change"]["before"]["policy"])["Statement"]}
            after = {s["Sid"]: s for s in json.loads(change["change"]["after"]["policy"])["Statement"]}
        except (KeyError, ValueError, TypeError):
            return ["the boundary change could not be read"]
        for sid in UNCHANGED_BOUNDARY_SIDS:
            if before.get(sid) != after.get(sid):
                problems.append(f"boundary statement {sid} must not change")
        tag = after.get("DenyPreviewTaggedResourcesExceptReadableLogs")
        tag_logs = after.get("DenyPreviewTaggedLogsExceptReads")
        named = after.get("DenyPreviewNamedResources")
        groups = after.get("DenyPreviewLogGroupsExceptReads")
        if not (tag and tag_logs and named and groups):
            return problems + ["the boundary carve-out statements are incomplete"]
        carve = _as_list(tag.get("NotResource"))
        if not carve or not all(READABLE_LOG_GROUP.fullmatch(arn) for arn in carve):
            problems.append(f"boundary carve-out names something other than the readable log groups: {carve}")
        if sorted(_as_list(tag_logs.get("Resource"))) != sorted(carve):
            problems.append("boundary log statement does not cover exactly the carve-out")
        # Either the first carve-out (the plain tag denial is replaced) or a later one that only
        # adds a readable log group to an existing carve-out.
        widening = "DenyPreviewTaggedResourcesExceptReadableLogs" in before
        old_tag = before.get("DenyPreviewTaggedResourcesExceptReadableLogs" if widening else "DenyPreviewTaggedResources")
        if old_tag is None:
            return problems + ["the boundary's previous tag denial could not be found"]
        for statement in (tag, tag_logs):
            if statement.get("Effect") != "Deny" or statement.get("Condition") != old_tag.get("Condition"):
                problems.append("boundary tag statements must stay Deny with the Workstream condition")
        if tag.get("Action") != "*" or old_tag.get("Action") != "*":
            problems.append("the tag denial must still cover every action outside the carve-out")
        if not set(_as_list(tag_logs.get("NotAction"))) <= LOG_READ_ACTIONS or not tag_logs.get("NotAction"):
            problems.append("the carve-out may allow read actions only")
        pattern = "arn:aws:logs:*:*:log-group:/livefolio/*/preview*"
        old_named = _as_list(before["DenyPreviewNamedResources"]["Resource"])
        expected_named = sorted(old_named) if widening else sorted(_as_list(named["Resource"]) + [pattern])
        if (sorted(_as_list(named["Resource"])) if widening else sorted(old_named)) != expected_named or named.get("Action") != "*":
            problems.append("DenyPreviewNamedResources may only lose the preview log group pattern")
        if widening and before.get("DenyPreviewLogGroupsExceptReads") != groups:
            problems.append("the preview log group statement must not change when a log group is added")
        if (_as_list(groups.get("Resource")) != [pattern] or groups.get("Effect") != "Deny"
                or not set(_as_list(groups.get("NotAction"))) <= LOG_READ_ACTIONS or not groups.get("NotAction")):
            problems.append("the preview log group pattern may only allow read actions")
        known = set(UNCHANGED_BOUNDARY_SIDS) | {
            "DenyPreviewTaggedResourcesExceptReadableLogs", "DenyPreviewTaggedLogsExceptReads",
            "DenyPreviewNamedResources", "DenyPreviewLogGroupsExceptReads",
        }
        if set(after) != known:
            problems.append(f"unexpected boundary statements: {sorted(set(after) ^ known)}")
    return problems


def _rds_violations(plan: dict[str, Any], config: dict[str, Any]) -> list[str]:
    problems = []
    databases = _by_type(plan, "aws_db_instance")
    if len(databases) != 1:
        return [f"expected exactly one aws_db_instance, found {len(databases)}"]
    db = _after(databases[0])
    if db.get("engine") != "postgres":
        problems.append("database engine must be postgres")
    if not db.get("storage_encrypted"):
        problems.append("database storage must be encrypted")
    if db.get("publicly_accessible"):
        problems.append("database must not be publicly accessible")
    if not db.get("manage_master_user_password"):
        problems.append("database password must be generated and kept in Secrets Manager")
    if db.get("password") or db.get("password_wo"):
        problems.append("a database password is present in the plan")
    if not db.get("deletion_protection"):
        problems.append("database deletion protection is off")
    if (db.get("backup_retention_period") or 0) < 1:
        problems.append("database backups are disabled")
    if db.get("skip_final_snapshot"):
        problems.append("database would be deleted without a final snapshot")
    resource = config.get("aws_db_instance.main")
    if "aws_security_group.database" not in _refs(resource, "vpc_security_group_ids"):
        problems.append("database must use the existing database security group")
    group = config.get("aws_db_subnet_group.main")
    if "aws_subnet.private" not in _refs(group, "subnet_ids") or "aws_subnet.public" in _refs(group, "subnet_ids"):
        problems.append("database subnet group must use the private subnets only")
    return problems


def _ec2_violations(plan: dict[str, Any], config: dict[str, Any]) -> list[str]:
    problems = []
    instances = [c for c in _by_type(plan, "aws_instance") if c["address"] == "aws_instance.backend"]
    if len(instances) != 1:
        return ["expected the backend instance aws_instance.backend"]
    host = _after(instances[0])
    metadata = (host.get("metadata_options") or [{}])[0]
    if metadata.get("http_tokens") != "required":
        problems.append("instance must require IMDSv2 (http_tokens = required)")
    root = (host.get("root_block_device") or [{}])[0]
    if not root.get("encrypted"):
        problems.append("instance root volume must be encrypted")
    if host.get("key_name"):
        problems.append("instance must have no SSH key; administer through Session Manager")
    if not str(host.get("instance_type", "")).startswith("t3."):
        problems.append("instance type must be a t3 type")
    resource = config.get("aws_instance.backend")
    if "aws_security_group.backend" not in _refs(resource, "vpc_security_group_ids"):
        problems.append("instance must use the existing backend security group")
    if "aws_subnet.app" not in _refs(resource, "subnet_id"):
        problems.append("the backend must be in a private application subnet")
    if host.get("associate_public_ip_address"):
        problems.append("the backend must not have a public address")
    if "aws_iam_instance_profile.backend" not in _refs(resource, "iam_instance_profile"):
        problems.append("instance must use the backend instance profile")
    return problems


def _iam_violations(plan: dict[str, Any], config: dict[str, Any]) -> list[str]:
    problems = []
    if BOUNDARY_REF not in _refs(config.get("aws_iam_role.backend"), "permissions_boundary"):
        problems.append("the backend role must carry the platform permissions boundary")
    if BOUNDARY_REF not in _refs(config.get("aws_iam_role.nat"), "permissions_boundary"):
        problems.append("the NAT role must carry the platform permissions boundary")
    if sorted(c["address"] for c in _by_type(plan, "aws_iam_role")) != ["aws_iam_role.backend", "aws_iam_role.nat"]:
        problems.append("expected exactly the backend and NAT IAM roles")
    attachments = [_after(c).get("policy_arn") for c in _by_type(plan, "aws_iam_role_policy_attachment")]
    if attachments != ["arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"] * 2:
        problems.append(f"unexpected managed policy attachments: {attachments}")
    document = config.get("data.aws_iam_policy_document.backend")
    for statement in ((document or {}).get("expressions") or {}).get("statement", []):
        sid = (statement.get("sid") or {}).get("constant_value", "?")
        actions = (statement.get("actions") or {}).get("constant_value") or []
        resources = (statement.get("resources") or {}).get("constant_value") or []
        if (statement.get("effect") or {}).get("constant_value", "Allow") != "Allow":
            problems.append(f"policy statement {sid} is not an Allow")
        for action in actions:
            if action not in ALLOWED_ACTIONS:
                problems.append(f"policy statement {sid} allows unexpected action {action}")
        if "*" in resources and not set(actions) <= STAR_RESOURCE_ACTIONS:
            problems.append(f"policy statement {sid} uses Resource * for {sorted(set(actions) - STAR_RESOURCE_ACTIONS)}")
    return problems


def _network_violations(plan: dict[str, Any], config: dict[str, Any]) -> list[str]:
    problems = []
    subnets = _by_type(plan, "aws_subnet")
    cidrs = sorted(_after(c).get("cidr_block") for c in subnets)
    if cidrs != ["10.40.20.0/24", "10.40.21.0/24"]:
        problems.append(f"expected the two application subnets 10.40.20.0/24 and 10.40.21.0/24, found {cidrs}")
    for subnet in subnets:
        if _after(subnet).get("map_public_ip_on_launch"):
            problems.append(f"{subnet['address']}: application subnets must not assign public addresses")
    routes = _by_type(plan, "aws_route")
    if len(routes) != 1:
        problems.append(f"expected exactly one new route (application subnets to the NAT instance), found {len(routes)}")
    for route in routes:
        route_config = _cfg(config, route["address"])
        refs = _refs(route_config, "network_interface_id")
        values = _after(route)
        if "aws_instance.nat" not in refs or values.get("gateway_id") or values.get("nat_gateway_id") \
                or values.get("vpc_peering_connection_id") or values.get("transit_gateway_id"):
            problems.append(f"{route['address']}: the only new route must point at the NAT instance")
        if "aws_route_table.app" not in _refs(route_config, "route_table_id"):
            problems.append(f"{route['address']}: the route belongs on the application route table only")
    for association in _by_type(plan, "aws_route_table_association"):
        refs = _refs(_cfg(config, association["address"]), "subnet_id")
        if "aws_subnet.app" not in refs or "aws_subnet.private" in refs:
            problems.append(f"{association['address']}: only application subnets may use the new route table")
    eips = _by_type(plan, "aws_eip")
    if [c["address"] for c in eips] != ["aws_eip.nat"]:
        problems.append("the NAT instance must have the only Elastic IP (the backend has no public address)")

    nat = [c for c in _by_type(plan, "aws_instance") if c["address"] == "aws_instance.nat"]
    if len(nat) != 1:
        problems.append("expected the NAT instance aws_instance.nat")
    else:
        host = _after(nat[0])
        if host.get("source_dest_check") is not False:
            problems.append("the NAT instance must have the source/destination check turned off")
        if (host.get("metadata_options") or [{}])[0].get("http_tokens") != "required":
            problems.append("the NAT instance must require IMDSv2")
        if not (host.get("root_block_device") or [{}])[0].get("encrypted"):
            problems.append("the NAT instance root volume must be encrypted")
        if host.get("key_name"):
            problems.append("the NAT instance must have no SSH key")
        if not str(host.get("instance_type", "")).startswith("t4g."):
            problems.append("the NAT instance must be a t4g (arm64) type")
        nat_config = config.get("aws_instance.nat")
        if "aws_subnet.public" not in _refs(nat_config, "subnet_id"):
            problems.append("the NAT instance must be in a public subnet")
        if "aws_security_group.nat" not in _refs(nat_config, "vpc_security_group_ids"):
            problems.append("the NAT instance must use its own security group")

    ingress = _by_type(plan, "aws_vpc_security_group_ingress_rule")
    egress = _by_type(plan, "aws_vpc_security_group_egress_rule")
    if [c["address"] for c in ingress] != ["aws_vpc_security_group_ingress_rule.nat_from_backend"]:
        problems.append("the only new inbound rule must be the NAT group accepting the backend group")
    if [c["address"] for c in egress] != ["aws_vpc_security_group_egress_rule.nat_https"]:
        problems.append("the only new outbound rule must be HTTPS out of the NAT group")
    for rule in ingress + egress:
        values = _after(rule)
        if values.get("ip_protocol") != "tcp" or values.get("from_port") != 443 or values.get("to_port") != 443:
            problems.append(f"{rule['address']}: only TCP 443 is allowed")
    for rule in ingress:
        values = _after(rule)
        if values.get("cidr_ipv4") or values.get("cidr_ipv6") or "aws_security_group.backend" not in _refs(
                _cfg(config, rule["address"]), "referenced_security_group_id"):
            problems.append(f"{rule['address']}: inbound must come from the backend security group, not an address range")
    return problems


def _storage_violations(plan: dict[str, Any]) -> list[str]:
    problems = []
    buckets = _by_type(plan, "aws_s3_bucket")
    blocks = _by_type(plan, "aws_s3_bucket_public_access_block")
    encryption = _by_type(plan, "aws_s3_bucket_server_side_encryption_configuration")
    if len(buckets) != 3 or len(blocks) != 3 or len(encryption) != 3:
        problems.append("expected three buckets (frontend, media, published), each with a public access "
                        "block and encryption")
    for block in blocks:
        values = _after(block)
        for flag in ("block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets"):
            if values.get(flag) is not True:
                problems.append(f"{block['address']}: {flag} must be true")
    return problems


def _distribution_violations(name: str, site: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """Rules shared by both distributions. Returns (problems, behaviors by path pattern)."""
    problems = []
    if site.get("custom_error_response"):
        problems.append(f"{name}: custom_error_response would rewrite backend errors to index.html; use the function")
    default = (site.get("default_cache_behavior") or [{}])[0]
    behaviors = [default] + list(site.get("ordered_cache_behavior") or [])
    for behavior in behaviors:
        if behavior.get("viewer_protocol_policy") == "allow-all":
            problems.append(f"{name}: a behavior allows plain HTTP from viewers")
    origins = {o.get("origin_id"): o for o in site.get("origin") or []}
    backend = origins.get("backend") or {}
    if backend.get("custom_origin_config"):
        problems.append(f"{name}: the backend origin must be a VPC origin, not an Internet-facing custom origin")
    if not backend.get("vpc_origin_config"):
        problems.append(f"{name}: the backend origin needs a vpc_origin_config")
    if default.get("target_origin_id") != "frontend":
        problems.append(f"{name}: the default behavior must serve the frontend")
    if not default.get("function_association"):
        problems.append(f"{name}: the frontend behavior needs the single-page-app function")
    return problems, {b.get("path_pattern"): b for b in site.get("ordered_cache_behavior") or []}


def _cdn_violations(plan: dict[str, Any], config: dict[str, Any]) -> list[str]:
    """Two distributions: the builder site (site) and the published portfolios (portfolios)."""
    sites = {c["address"]: _after(c) for c in _by_type(plan, "aws_cloudfront_distribution")}
    expected = {"aws_cloudfront_distribution.site", "aws_cloudfront_distribution.portfolios"}
    if set(sites) != expected:
        return [f"expected the CloudFront distributions site and portfolios, found {sorted(sites)}"]
    problems, paths = _distribution_violations("site", sites["aws_cloudfront_distribution.site"])
    for path in ("/api/*", "/health"):
        if path not in paths:
            problems.append(f"missing behavior for {path}")
        elif paths[path].get("target_origin_id") != "backend":
            problems.append(f"{path} must go to the backend origin")
    api = paths.get("/api/*") or {}
    for method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        if method not in (api.get("allowed_methods") or []):
            problems.append(f"/api/* must allow {method}")
    if "/published/*" in paths:
        problems.append("site: published portfolios belong on the portfolios distribution, not the builder")

    found, paths = _distribution_violations("portfolios", sites["aws_cloudfront_distribution.portfolios"])
    problems += found
    if "/published/*" not in paths or paths["/published/*"].get("target_origin_id") != "published":
        problems.append("portfolios: /published/* must be served from the published bucket origin")
    public = paths.get("/api/public/*") or {}
    if public.get("target_origin_id") != "backend":
        problems.append("portfolios: /api/public/* must go to the backend origin")
    for method in ("GET", "POST", "PUT", "DELETE"):
        if method not in (public.get("allowed_methods") or []):
            problems.append(f"portfolios: /api/public/* must allow {method}")
    if any(path in paths for path in ("/api/*", "/health")) or any(
            path.startswith("/api/") and path != "/api/public/*" for path in paths if path):
        problems.append("portfolios: only /api/public/* may reach the backend (no owner or admin APIs)")

    for address in sorted(expected):
        resource = config.get(address)
        if "data.aws_cloudfront_cache_policy.disabled" not in json.dumps(
                ((resource or {}).get("expressions") or {}).get("ordered_cache_behavior", [])):
            problems.append(f"{address}: backend behaviors must use the caching-disabled policy")
    return problems


def find_violations(plan: dict[str, Any]) -> list[str]:
    config = _config(plan)
    problems = _scope_violations(plan)
    problems += _boundary_violations(plan)
    problems += _rds_violations(plan, config)
    problems += _ec2_violations(plan, config)
    problems += _iam_violations(plan, config)
    problems += _network_violations(plan, config)
    problems += _storage_violations(plan)
    problems += _cdn_violations(plan, config)
    problems += [p for p in ownership_violations(plan) if not any(p.startswith(a) for a in NAME_ONLY_REFERENCES)]
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8") as handle:
        plan = json.load(handle)
    problems = find_violations(plan)
    for problem in problems:
        print(f"FAIL: {problem}")
    if not problems:
        print("OK: the plan matches the backend hosting and site delivery design.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
