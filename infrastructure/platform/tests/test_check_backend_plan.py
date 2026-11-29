"""Tests for check_backend_plan. Run from the repository root:

    python -m unittest discover -s infrastructure/platform/tests -v
"""

import copy
import json
import os
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(__file__))

from check_backend_plan import find_violations  # noqa: E402

PLATFORM = Path(__file__).resolve().parents[1]


def create(address, **after):
    return {"address": address, "type": address.split(".")[0], "mode": "managed",
            "change": {"actions": ["create"], "after": after, "after_unknown": {}}}


def refs(*names):
    return {"references": list(names)}


def baseline():
    """A plan that satisfies every rule; each test breaks one thing."""
    changes = [
        create("aws_db_instance.main", engine="postgres", storage_encrypted=True, publicly_accessible=False,
               manage_master_user_password=True, deletion_protection=True, backup_retention_period=7,
               skip_final_snapshot=False),
        create("aws_instance.backend", instance_type="t3.small", key_name=None, associate_public_ip_address=False,
               metadata_options=[{"http_tokens": "required"}], root_block_device=[{"encrypted": True}]),
        create("aws_instance.nat", instance_type="t4g.nano", key_name=None, source_dest_check=False,
               metadata_options=[{"http_tokens": "required"}], root_block_device=[{"encrypted": True}]),
        create("aws_iam_role.backend"),
        create("aws_iam_role.nat"),
        create("aws_iam_role_policy_attachment.backend_ssm_core",
               policy_arn="arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"),
        create("aws_iam_role_policy_attachment.nat_ssm_core",
               policy_arn="arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"),
        create("aws_subnet.app[0]", cidr_block="10.40.20.0/24", map_public_ip_on_launch=False),
        create("aws_subnet.app[1]", cidr_block="10.40.21.0/24", map_public_ip_on_launch=False),
        create("aws_route.app_outbound_via_nat", destination_cidr_block="0.0.0.0/0"),
        create("aws_route_table_association.app[0]"),
        create("aws_route_table_association.app[1]"),
        create("aws_eip.nat"),
        create("aws_vpc_security_group_ingress_rule.nat_from_backend", ip_protocol="tcp", from_port=443, to_port=443,
               cidr_ipv4=None, cidr_ipv6=None),
        create("aws_vpc_security_group_egress_rule.nat_https", ip_protocol="tcp", from_port=443, to_port=443,
               cidr_ipv4="0.0.0.0/0"),
        create("aws_cloudfront_distribution.site",
               default_cache_behavior=[{"target_origin_id": "frontend", "viewer_protocol_policy": "redirect-to-https",
                                        "function_association": [{"event_type": "viewer-request"}]}],
               origin=[{"origin_id": "backend", "vpc_origin_config": [{"vpc_origin_id": "vo-1"}], "custom_origin_config": []},
                       {"origin_id": "frontend"}],
               ordered_cache_behavior=[
                   {"path_pattern": "/api/*", "target_origin_id": "backend", "viewer_protocol_policy": "https-only",
                    "allowed_methods": ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]},
                   {"path_pattern": "/health", "target_origin_id": "backend", "viewer_protocol_policy": "https-only",
                    "allowed_methods": ["GET", "HEAD", "OPTIONS"]},
               ], custom_error_response=[]),
        create("aws_cloudfront_distribution.portfolios",
               default_cache_behavior=[{"target_origin_id": "frontend", "viewer_protocol_policy": "redirect-to-https",
                                        "function_association": [{"event_type": "viewer-request"}]}],
               origin=[{"origin_id": "backend", "vpc_origin_config": [{"vpc_origin_id": "vo-1"}], "custom_origin_config": []},
                       {"origin_id": "frontend"}, {"origin_id": "published"}],
               ordered_cache_behavior=[
                   {"path_pattern": "/published/*", "target_origin_id": "published",
                    "viewer_protocol_policy": "redirect-to-https", "allowed_methods": ["GET", "HEAD", "OPTIONS"]},
                   {"path_pattern": "/api/public/*", "target_origin_id": "backend", "viewer_protocol_policy": "https-only",
                    "allowed_methods": ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]},
               ], custom_error_response=[]),
    ]
    for name in ("frontend", "media", "published"):
        changes += [
            create(f"aws_s3_bucket.{name}"),
            create(f"aws_s3_bucket_public_access_block.{name}", block_public_acls=True, block_public_policy=True,
                   ignore_public_acls=True, restrict_public_buckets=True),
            create(f"aws_s3_bucket_server_side_encryption_configuration.{name}"),
        ]
    changes.append({"address": "aws_vpc.main", "type": "aws_vpc", "mode": "managed",
                    "change": {"actions": ["no-op"], "after": {}}})
    resources = [
        {"address": "aws_db_instance.main", "expressions": {"vpc_security_group_ids": refs("aws_security_group.database.id")}},
        {"address": "aws_db_subnet_group.main", "expressions": {"subnet_ids": refs("aws_subnet.private")}},
        {"address": "aws_instance.backend", "expressions": {
            "vpc_security_group_ids": refs("aws_security_group.backend.id"), "subnet_id": refs("aws_subnet.app[0].id"),
            "iam_instance_profile": refs("aws_iam_instance_profile.backend.name")}},
        {"address": "aws_instance.nat", "expressions": {
            "vpc_security_group_ids": refs("aws_security_group.nat.id"), "subnet_id": refs("aws_subnet.public[0].id")}},
        {"address": "aws_route.app_outbound_via_nat", "expressions": {
            "network_interface_id": refs("aws_instance.nat.primary_network_interface_id"),
            "route_table_id": refs("aws_route_table.app.id")}},
        {"address": "aws_route_table_association.app", "expressions": {"subnet_id": refs("aws_subnet.app[count.index].id")}},
        {"address": "aws_vpc_security_group_ingress_rule.nat_from_backend", "expressions": {
            "referenced_security_group_id": refs("aws_security_group.backend.id")}},
        {"address": "aws_iam_role.backend", "expressions": {"permissions_boundary": refs("aws_iam_policy.platform_boundary.arn")}},
        {"address": "aws_iam_role.nat", "expressions": {"permissions_boundary": refs("aws_iam_policy.platform_boundary.arn")}},
        {"address": "aws_cloudfront_distribution.site", "expressions": {"ordered_cache_behavior": [
            {"cache_policy_id": refs("data.aws_cloudfront_cache_policy.disabled.id")}]}},
        {"address": "aws_cloudfront_distribution.portfolios", "expressions": {"ordered_cache_behavior": [
            {"cache_policy_id": refs("data.aws_cloudfront_cache_policy.disabled.id")}]}},
        {"address": "data.aws_iam_policy_document.backend", "expressions": {"statement": [
            {"sid": {"constant_value": "EcrLogin"}, "actions": {"constant_value": ["ecr:GetAuthorizationToken"]},
             "resources": {"constant_value": ["*"]}},
            {"sid": {"constant_value": "Media"}, "actions": {"constant_value": ["s3:GetObject", "s3:PutObject"]},
             "resources": refs("aws_s3_bucket.media.arn")},
        ]}},
    ]
    return {"resource_changes": changes, "configuration": {"root_module": {"resources": resources}}}


def resource(plan, address):
    return next(c for c in plan["resource_changes"] if c["address"] == address)


def config(plan, address):
    return next(r for r in plan["configuration"]["root_module"]["resources"] if r["address"] == address)


class BackendPlanTests(unittest.TestCase):
    def assertFlags(self, plan, text):
        problems = find_violations(plan)
        self.assertTrue(any(text in p for p in problems), f"{text!r} not in {problems}")

    def test_compliant_plan_passes(self):
        self.assertEqual(find_violations(baseline()), [])

    def test_unplanned_resource_type_is_refused(self):
        plan = baseline()
        plan["resource_changes"].append(create("aws_nat_gateway.main"))
        self.assertFlags(plan, "aws_nat_gateway")

    def test_deleting_or_replacing_anything_is_refused(self):
        plan = baseline()
        resource(plan, "aws_vpc.main")["change"]["actions"] = ["delete", "create"]
        self.assertFlags(plan, "deletes or replaces")

    def test_only_cognito_callback_lists_may_change(self):
        plan = baseline()
        plan["resource_changes"].append({
            "address": "aws_cognito_user_pool_client.web", "type": "aws_cognito_user_pool_client", "mode": "managed",
            "change": {"actions": ["update"], "before": {"callback_urls": ["a"], "name": "x"},
                       "after": {"callback_urls": ["a", "b"], "name": "x"},
                       "after_unknown": {"logout_urls": True, "allowed_oauth_flows": [False]}}})
        self.assertEqual(find_violations(plan), [])
        resource(plan, "aws_cognito_user_pool_client.web")["change"]["after"]["name"] = "y"
        self.assertFlags(plan, "attribute name changes")

    def test_other_existing_resources_may_not_change(self):
        plan = baseline()
        resource(plan, "aws_vpc.main")["change"]["actions"] = ["update"]
        self.assertFlags(plan, "existing resource would change")

    def test_database_must_be_private_encrypted_and_protected(self):
        for field, value, text in (
            ("publicly_accessible", True, "publicly accessible"),
            ("storage_encrypted", False, "encrypted"),
            ("deletion_protection", False, "deletion protection"),
            ("backup_retention_period", 0, "backups"),
            ("manage_master_user_password", False, "Secrets Manager"),
            ("password", "hunter2", "password is present"),
        ):
            plan = baseline()
            resource(plan, "aws_db_instance.main")["change"]["after"][field] = value
            self.assertFlags(plan, text)

    def test_database_must_use_private_subnets_and_database_group(self):
        plan = baseline()
        config(plan, "aws_db_subnet_group.main")["expressions"]["subnet_ids"] = refs("aws_subnet.public")
        self.assertFlags(plan, "private subnets")
        plan = baseline()
        config(plan, "aws_db_instance.main")["expressions"]["vpc_security_group_ids"] = refs("aws_security_group.backend.id")
        self.assertFlags(plan, "database security group")

    def test_instance_rules(self):
        for mutate, text in (
            (lambda a: a.update(metadata_options=[{"http_tokens": "optional"}]), "IMDSv2"),
            (lambda a: a.update(root_block_device=[{"encrypted": False}]), "encrypted"),
            (lambda a: a.update(key_name="laptop"), "SSH key"),
        ):
            plan = baseline()
            mutate(resource(plan, "aws_instance.backend")["change"]["after"])
            self.assertFlags(plan, text)

    def test_backend_has_no_public_address_and_lives_in_the_application_subnet(self):
        plan = baseline()
        resource(plan, "aws_instance.backend")["change"]["after"]["associate_public_ip_address"] = True
        self.assertFlags(plan, "must not have a public address")
        plan = baseline()
        config(plan, "aws_instance.backend")["expressions"]["subnet_id"] = refs("aws_subnet.public[0].id")
        self.assertFlags(plan, "private application subnet")

    def test_nat_instance_rules(self):
        for mutate, text in (
            (lambda a: a.update(source_dest_check=True), "source/destination check"),
            (lambda a: a.update(metadata_options=[{"http_tokens": "optional"}]), "require IMDSv2"),
            (lambda a: a.update(root_block_device=[{"encrypted": False}]), "must be encrypted"),
            (lambda a: a.update(key_name="laptop"), "no SSH key"),
            (lambda a: a.update(instance_type="t3.nano"), "t4g"),
        ):
            plan = baseline()
            mutate(resource(plan, "aws_instance.nat")["change"]["after"])
            self.assertFlags(plan, text)
        plan = baseline()
        config(plan, "aws_instance.nat")["expressions"]["subnet_id"] = refs("aws_subnet.app[0].id")
        self.assertFlags(plan, "NAT instance must be in a public subnet")

    def test_only_the_nat_route_is_added_and_never_to_the_database_subnets(self):
        plan = baseline()
        resource(plan, "aws_route.app_outbound_via_nat")["change"]["after"]["gateway_id"] = "igw-123"
        self.assertFlags(plan, "must point at the NAT instance")
        plan = baseline()
        plan["resource_changes"].append(create("aws_route.second", destination_cidr_block="0.0.0.0/0"))
        self.assertFlags(plan, "exactly one new route")
        plan = baseline()
        config(plan, "aws_route_table_association.app")["expressions"]["subnet_id"] = refs("aws_subnet.private[0].id")
        self.assertFlags(plan, "only application subnets")
        plan = baseline()
        plan["resource_changes"].append(create("aws_nat_gateway.main"))
        self.assertFlags(plan, "aws_nat_gateway")

    def test_nat_security_group_accepts_only_the_backend_group_on_https(self):
        plan = baseline()
        resource(plan, "aws_vpc_security_group_ingress_rule.nat_from_backend")["change"]["after"]["cidr_ipv4"] = "0.0.0.0/0"
        self.assertFlags(plan, "not an address range")
        plan = baseline()
        resource(plan, "aws_vpc_security_group_egress_rule.nat_https")["change"]["after"]["from_port"] = 0
        self.assertFlags(plan, "only TCP 443")
        plan = baseline()
        plan["resource_changes"].append(create("aws_vpc_security_group_ingress_rule.extra"))
        self.assertFlags(plan, "only new inbound rule")

    def test_backend_origin_must_be_a_vpc_origin(self):
        plan = baseline()
        origin = resource(plan, "aws_cloudfront_distribution.site")["change"]["after"]["origin"][0]
        origin["custom_origin_config"] = [{"http_port": 8000}]
        self.assertFlags(plan, "VPC origin")
        plan = baseline()
        resource(plan, "aws_cloudfront_distribution.site")["change"]["after"]["origin"][0]["vpc_origin_config"] = []
        self.assertFlags(plan, "vpc_origin_config")
        plan = baseline()
        behaviors = resource(plan, "aws_cloudfront_distribution.portfolios")["change"]["after"]["ordered_cache_behavior"]
        behaviors[0]["target_origin_id"] = "frontend"
        self.assertFlags(plan, "published bucket origin")

    def test_role_needs_the_boundary(self):
        plan = baseline()
        config(plan, "aws_iam_role.backend")["expressions"]["permissions_boundary"] = {}
        self.assertFlags(plan, "backend role must carry")

    def test_policy_may_not_use_star_or_unlisted_actions(self):
        plan = baseline()
        statement = config(plan, "data.aws_iam_policy_document.backend")["expressions"]["statement"][1]
        statement["resources"] = {"constant_value": ["*"]}
        self.assertFlags(plan, "Resource *")
        plan = baseline()
        statement = config(plan, "data.aws_iam_policy_document.backend")["expressions"]["statement"][1]
        statement["actions"] = {"constant_value": ["s3:*"]}
        self.assertFlags(plan, "unexpected action s3:*")

    def test_buckets_must_block_public_access(self):
        plan = baseline()
        resource(plan, "aws_s3_bucket_public_access_block.media")["change"]["after"]["block_public_policy"] = False
        self.assertFlags(plan, "block_public_policy")

    def test_cloudfront_rules(self):
        for mutate, text in (
            (lambda a: a.update(custom_error_response=[{"error_code": 404}]), "custom_error_response"),
            (lambda a: a["default_cache_behavior"][0].update(viewer_protocol_policy="allow-all"), "plain HTTP"),
            (lambda a: a["ordered_cache_behavior"][0].update(allowed_methods=["GET", "HEAD"]), "must allow POST"),
            (lambda a: a["ordered_cache_behavior"][0].update(target_origin_id="frontend"), "backend origin"),
            (lambda a: a["default_cache_behavior"][0].update(function_association=[]), "single-page-app"),
        ):
            plan = baseline()
            mutate(resource(plan, "aws_cloudfront_distribution.site")["change"]["after"])
            self.assertFlags(plan, text)

    def test_portfolios_are_separate_from_the_builder(self):
        plan = baseline()
        builder = resource(plan, "aws_cloudfront_distribution.site")["change"]["after"]["ordered_cache_behavior"]
        builder.append({"path_pattern": "/published/*", "target_origin_id": "published"})
        self.assertFlags(plan, "belong on the portfolios distribution")
        plan = baseline()
        portfolios = resource(plan, "aws_cloudfront_distribution.portfolios")["change"]["after"]["ordered_cache_behavior"]
        portfolios.append({"path_pattern": "/api/*", "target_origin_id": "backend"})
        self.assertFlags(plan, "only /api/public/*")
        plan = baseline()
        portfolios = resource(plan, "aws_cloudfront_distribution.portfolios")["change"]["after"]["ordered_cache_behavior"]
        portfolios[1].update(allowed_methods=["GET", "HEAD"])
        self.assertFlags(plan, "/api/public/* must allow POST")
        plan = baseline()
        plan["resource_changes"] = [c for c in plan["resource_changes"]
                                    if c["address"] != "aws_cloudfront_distribution.portfolios"]
        self.assertFlags(plan, "expected the CloudFront distributions")

    def test_preview_stack_names_are_flagged_except_the_cluster_name_setting(self):
        plan = baseline()
        plan["resource_changes"].append(create(
            'aws_ssm_parameter.backend_environment["MONITORING_PREVIEW_CLUSTER_NAME"]',
            name="/livefolio/dev/platform/backend/env/MONITORING_PREVIEW_CLUSTER_NAME", value="livefolio-dev-previews"))
        self.assertEqual(find_violations(plan), [])
        plan["resource_changes"].append(create("aws_ssm_parameter.other", name="/x", value="livefolio-dev-previews-queue"))
        self.assertFlags(plan, "preview")


LOGS = ["arn:aws:logs:*:*:log-group:/livefolio/dev/preview-tasks:*", "arn:aws:logs:*:*:log-group:/livefolio/dev/preview-tasks"]
TAG = {"StringEqualsIgnoreCase": {"aws:ResourceTag/Workstream": "Previews"}}
NAMED = ["arn:aws:ssm:*:*:parameter/livefolio/*/previews/*", "arn:aws:s3:::livefolio-*-previews-*"]
PATTERN = "arn:aws:logs:*:*:log-group:/livefolio/*/preview*"
READS = ["logs:DescribeLogStreams", "logs:FilterLogEvents", "logs:GetLogEvents"]
FIXED = [
    {"Sid": "AllowWithinBoundary", "Effect": "Allow", "Action": "*", "Resource": "*"},
    {"Sid": "DenyCreatingPreviewTaggedResources", "Effect": "Deny", "Action": "*", "Resource": "*"},
    {"Sid": "DenyBoundaryTampering", "Effect": "Deny", "Action": ["iam:DeleteRolePermissionsBoundary"], "Resource": "*"},
    {"Sid": "DenyEditingThisBoundary", "Effect": "Deny", "Action": ["iam:CreatePolicyVersion"], "Resource": "x"},
    {"Sid": "DenyRolesWithoutThisBoundary", "Effect": "Deny", "Action": ["iam:CreateRole"], "Resource": "*"},
]


def boundary_plan():
    before = FIXED + [
        {"Sid": "DenyPreviewTaggedResources", "Effect": "Deny", "Action": "*", "Resource": "*", "Condition": TAG},
        {"Sid": "DenyPreviewNamedResources", "Effect": "Deny", "Action": "*", "Resource": NAMED + [PATTERN]},
    ]
    after = FIXED + [
        {"Sid": "DenyPreviewTaggedResourcesExceptReadableLogs", "Effect": "Deny", "Action": "*",
         "NotResource": LOGS, "Condition": TAG},
        {"Sid": "DenyPreviewTaggedLogsExceptReads", "Effect": "Deny", "NotAction": READS, "Resource": LOGS,
         "Condition": TAG},
        {"Sid": "DenyPreviewNamedResources", "Effect": "Deny", "Action": "*", "Resource": NAMED},
        {"Sid": "DenyPreviewLogGroupsExceptReads", "Effect": "Deny", "NotAction": READS, "Resource": PATTERN},
    ]
    plan = baseline()
    plan["resource_changes"].append({
        "address": "aws_iam_policy.platform_boundary", "type": "aws_iam_policy", "mode": "managed",
        "change": {"actions": ["update"], "after_unknown": {},
                   "before": {"policy": json.dumps({"Statement": before})},
                   "after": {"policy": json.dumps({"Statement": after})}}})
    return plan


def edit_boundary(plan, sid, **changes):
    document = json.loads(resource(plan, "aws_iam_policy.platform_boundary")["change"]["after"]["policy"])
    statement = next(s for s in document["Statement"] if s["Sid"] == sid)
    statement.update(changes)
    resource(plan, "aws_iam_policy.platform_boundary")["change"]["after"]["policy"] = json.dumps(document)


class BoundaryCarveOutTests(unittest.TestCase):
    def flags(self, plan):
        return find_violations(plan)

    def test_read_only_access_to_the_two_log_groups_is_the_one_allowed_change(self):
        self.assertEqual(self.flags(boundary_plan()), [])

    def test_the_carve_out_may_not_allow_writes(self):
        plan = boundary_plan()
        edit_boundary(plan, "DenyPreviewTaggedLogsExceptReads", NotAction=READS + ["logs:DeleteLogGroup"])
        self.assertTrue(any("read actions only" in p for p in self.flags(plan)))
        plan = boundary_plan()
        edit_boundary(plan, "DenyPreviewLogGroupsExceptReads", NotAction=["logs:*"])
        self.assertTrue(any("only allow read actions" in p for p in self.flags(plan)))

    def test_the_carve_out_may_not_reach_other_preview_resources(self):
        plan = boundary_plan()
        edit_boundary(plan, "DenyPreviewTaggedResourcesExceptReadableLogs",
                      NotResource=LOGS + ["arn:aws:logs:*:*:log-group:/livefolio/dev/deployment-worker:*"])
        self.assertTrue(any("other than the readable log groups" in p for p in self.flags(plan)))
        plan = boundary_plan()
        edit_boundary(plan, "DenyPreviewTaggedResourcesExceptReadableLogs", NotResource=["*"])
        self.assertTrue(any("other than the readable log groups" in p for p in self.flags(plan)))

    def test_the_tag_condition_and_other_statements_must_stay(self):
        plan = boundary_plan()
        edit_boundary(plan, "DenyPreviewTaggedResourcesExceptReadableLogs", Condition={})
        self.assertTrue(any("Workstream condition" in p for p in self.flags(plan)))
        plan = boundary_plan()
        edit_boundary(plan, "DenyBoundaryTampering", Action=["iam:Nothing"])
        self.assertTrue(any("DenyBoundaryTampering must not change" in p for p in self.flags(plan)))
        plan = boundary_plan()
        edit_boundary(plan, "DenyPreviewNamedResources", Resource=["arn:aws:ssm:*:*:parameter/livefolio/*/previews/*"])
        self.assertTrue(any("only lose the preview log group pattern" in p for p in self.flags(plan)))


class SourceTests(unittest.TestCase):
    """Properties of the Terraform source that a plan cannot show (the policy is unknown until apply)."""

    def test_preview_invoke_is_limited_to_the_exact_api(self):
        source = (PLATFORM / "backend_iam.tf").read_text()
        self.assertIn('actions   = ["execute-api:Invoke"]', source)
        self.assertIn("resources = local.preview_api_invoke_arns", source)
        self.assertIn("${var.preview_api_id}/${var.preview_api_stage}/${route}", source)

    def test_default_routes_are_exact_methods_with_no_wildcard_method(self):
        text = (PLATFORM / "variables.tf").read_text()
        block = text[text.index('variable "preview_api_routes"'):]
        block = block[: block.index("\n}\n")]
        routes = [line.strip().strip(",").strip('"') for line in block.splitlines() if line.strip().startswith('"') and "/" in line]
        self.assertEqual(len(routes), 19)
        self.assertIn("POST/v1/demo-videos/films", routes)
        self.assertIn("POST/v1/demo-videos/plans", routes)
        for route in routes:
            method, _, path = route.partition("/")
            self.assertIn(method, {"GET", "POST", "PUT", "DELETE"}, route)
            self.assertTrue(path.startswith("v1/"), route)

    def test_frontend_function_leaves_files_and_rewrites_routes(self):
        source = (PLATFORM / "cdn" / "spa-fallback.js").read_text()
        self.assertIn("indexOf('.') === -1", source)
        self.assertIn("/index.html", source)

    def test_cognito_keeps_local_urls_and_adds_the_site(self):
        # The updated callback list is unknown until apply, so the plan cannot show it.
        source = (PLATFORM / "locals.tf").read_text()
        for url in ("http://127.0.0.1:5173/", "http://localhost:5173/", "http://127.0.0.1:4173/", "http://localhost:4173/"):
            self.assertIn(f'"{url}"', source)
        self.assertIn('"https://${aws_cloudfront_distribution.site.domain_name}/"', source)

    def test_no_custom_error_responses_in_the_distribution(self):
        code = "\n".join(line for line in (PLATFORM / "cdn.tf").read_text().splitlines() if not line.lstrip().startswith("#"))
        self.assertNotIn("custom_error_response", code)


if __name__ == "__main__":
    unittest.main()
