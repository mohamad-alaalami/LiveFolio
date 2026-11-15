"""Tests for check_network_plan. Run from the repository root:

    python -m unittest discover -s infrastructure/platform/tests -v
"""

import copy
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))

from check_network_plan import dockerfile_port, find_violations  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]


def change(address, **after):
    resource_type = address.split(".")[0]
    return {
        "address": address, "type": resource_type, "mode": "managed",
        "change": {"actions": ["create"], "after": after},
    }


def config(address, **references):
    return {"address": address, "expressions": {k: {"references": v} for k, v in references.items()}}


def good_plan():
    def subnet(name, cidr, az, tier, public_ip):
        return change(f"aws_subnet.{name}", cidr_block=cidr, availability_zone=az,
                      map_public_ip_on_launch=public_ip, tags={"Tier": tier})

    return {
        "resource_changes": [
            change("aws_vpc.main", cidr_block="10.40.0.0/16", enable_dns_support=True, enable_dns_hostnames=True),
            change("aws_internet_gateway.main"),
            subnet("public[0]", "10.40.0.0/24", "us-east-1a", "public", True),
            subnet("public[1]", "10.40.1.0/24", "us-east-1b", "public", True),
            subnet("private[0]", "10.40.10.0/24", "us-east-1a", "private-isolated", False),
            subnet("private[1]", "10.40.11.0/24", "us-east-1b", "private-isolated", False),
            change("aws_route_table.public", route=[]),
            change("aws_route_table.private", route=[]),
            change("aws_route.public_internet", destination_cidr_block="0.0.0.0/0"),
            change("aws_security_group.backend", ingress=[], egress=[]),
            change("aws_security_group.database", ingress=[], egress=[]),
            change("aws_default_security_group.default", ingress=[], egress=[]),
            change("aws_vpc_security_group_ingress_rule.backend_from_cloudfront",
                   prefix_list_id="pl-123", from_port=8000, to_port=8000),
            change("aws_vpc_security_group_ingress_rule.database_from_backend", from_port=5432, to_port=5432),
            change("aws_vpc_security_group_egress_rule.backend_https",
                   cidr_ipv4="0.0.0.0/0", from_port=443, to_port=443),
            change("aws_vpc_security_group_egress_rule.backend_to_database", from_port=5432, to_port=5432),
        ],
        "configuration": {"root_module": {
            "resources": [
                config("aws_route.public_internet",
                       gateway_id=["aws_internet_gateway.main.id", "aws_internet_gateway.main"],
                       route_table_id=["aws_route_table.public.id", "aws_route_table.public"]),
                config("aws_route_table_association.public",
                       subnet_id=["aws_subnet.public"], route_table_id=["aws_route_table.public.id"]),
                config("aws_route_table_association.private",
                       subnet_id=["aws_subnet.private"], route_table_id=["aws_route_table.private.id"]),
                config("aws_vpc_security_group_ingress_rule.backend_from_cloudfront",
                       security_group_id=["aws_security_group.backend.id"],
                       prefix_list_id=["data.aws_ec2_managed_prefix_list.cloudfront_origin_facing.id"]),
                config("aws_vpc_security_group_ingress_rule.database_from_backend",
                       security_group_id=["aws_security_group.database.id"],
                       referenced_security_group_id=["aws_security_group.backend.id"]),
                config("aws_vpc_security_group_egress_rule.backend_https",
                       security_group_id=["aws_security_group.backend.id"]),
                config("aws_vpc_security_group_egress_rule.backend_to_database",
                       security_group_id=["aws_security_group.backend.id"],
                       referenced_security_group_id=["aws_security_group.database.id"]),
            ],
            "outputs": {
                "vpc_id": {"expression": {"references": ["aws_vpc.main.id", "aws_vpc.main"]}},
                "public_subnet_ids": {"expression": {"references": ["aws_subnet.public"]}},
                "private_subnet_ids": {"expression": {"references": ["aws_subnet.private"]}},
            },
        }},
    }


def replace_after(plan, address, **changes):
    plan = copy.deepcopy(plan)
    for item in plan["resource_changes"]:
        if item["address"] == address:
            item["change"]["after"].update(changes)
    return plan


def without(plan, address):
    plan = copy.deepcopy(plan)
    plan["resource_changes"] = [c for c in plan["resource_changes"] if c["address"] != address]
    return plan


class Accepted(unittest.TestCase):
    def test_agreed_design_passes(self):
        self.assertEqual(find_violations(good_plan(), "8000"), [])


class Rejected(unittest.TestCase):
    def has(self, plan, fragment, port="8000"):
        problems = find_violations(plan, port)
        self.assertTrue(any(fragment in p for p in problems), problems)

    def test_wrong_vpc_cidr(self):
        self.has(replace_after(good_plan(), "aws_vpc.main", cidr_block="10.0.0.0/16"), "VPC CIDR")

    def test_dns_disabled(self):
        self.has(replace_after(good_plan(), "aws_vpc.main", enable_dns_hostnames=False), "DNS")

    def test_public_subnet_without_public_ip(self):
        self.has(replace_after(good_plan(), "aws_subnet.public[0]", map_public_ip_on_launch=False), "map_public_ip_on_launch")

    def test_private_subnet_with_public_ip(self):
        self.has(replace_after(good_plan(), "aws_subnet.private[1]", map_public_ip_on_launch=True), "map_public_ip_on_launch")

    def test_subnets_in_one_zone_only(self):
        plan = replace_after(good_plan(), "aws_subnet.public[1]", availability_zone="us-east-1a")
        self.has(plan, "two distinct Availability Zones")

    def test_changed_layout(self):
        self.has(replace_after(good_plan(), "aws_subnet.private[0]", cidr_block="10.40.20.0/24"), "differ from")

    def test_second_route_gives_private_subnets_internet(self):
        plan = good_plan()
        plan["resource_changes"].append(change("aws_route.private_internet", destination_cidr_block="0.0.0.0/0"))
        self.has(plan, "exactly one route")

    def test_route_to_nat_is_not_the_internet_gateway(self):
        plan = good_plan()
        for resource in plan["configuration"]["root_module"]["resources"]:
            if resource["address"] == "aws_route.public_internet":
                resource["expressions"]["gateway_id"]["references"] = ["aws_nat_gateway.main.id"]
        self.has(plan, "Internet Gateway")

    def test_nat_gateway_and_elastic_ip_are_refused(self):
        plan = good_plan()
        plan["resource_changes"] += [change("aws_nat_gateway.main"), change("aws_eip.nat")]
        problems = find_violations(plan, "8000")
        self.assertEqual(len([p for p in problems if "not allowed in the network plan" in p]), 2)

    def test_database_open_to_internet(self):
        plan = replace_after(good_plan(), "aws_vpc_security_group_ingress_rule.database_from_backend", cidr_ipv4="0.0.0.0/0")
        self.has(plan, "whole Internet")

    def test_database_ingress_must_reference_backend_group(self):
        plan = good_plan()
        for resource in plan["configuration"]["root_module"]["resources"]:
            if resource["address"].endswith("database_from_backend"):
                resource["expressions"].pop("referenced_security_group_id")
        self.has(plan, "reference the backend group")

    def test_backend_port_must_match_dockerfile(self):
        self.has(good_plan(), "Dockerfile port 9000", port="9000")

    def test_backend_ingress_must_use_cloudfront_list(self):
        plan = replace_after(good_plan(), "aws_vpc_security_group_ingress_rule.backend_from_cloudfront", prefix_list_id=None)
        for resource in plan["configuration"]["root_module"]["resources"]:
            if resource["address"].endswith("backend_from_cloudfront"):
                resource["expressions"].pop("prefix_list_id")
        self.has(plan, "CloudFront origin-facing")

    def test_backend_egress_beyond_https_and_postgres(self):
        plan = replace_after(good_plan(), "aws_vpc_security_group_egress_rule.backend_https", from_port=0, to_port=65535)
        self.has(plan, "HTTPS (443) only")

    def test_inline_security_group_rules(self):
        plan = replace_after(good_plan(), "aws_security_group.backend", ingress=[{"from_port": 22}])
        self.has(plan, "separate rule resources")

    def test_default_security_group_must_stay_empty(self):
        plan = replace_after(good_plan(), "aws_default_security_group.default", egress=[{"from_port": 0}])
        self.has(plan, "separate rule resources")

    def test_missing_vpc(self):
        self.has(without(good_plan(), "aws_vpc.main"), "exactly one VPC")

    def test_renamed_output(self):
        plan = good_plan()
        outputs = plan["configuration"]["root_module"]["outputs"]
        outputs["subnet_ids_public"] = outputs.pop("public_subnet_ids")
        self.has(plan, "output public_subnet_ids is missing")

    def test_output_from_wrong_resource(self):
        plan = good_plan()
        plan["configuration"]["root_module"]["outputs"]["public_subnet_ids"]["expression"]["references"] = ["aws_subnet.private"]
        self.has(plan, "must come from aws_subnet.public")


class IndependentFromThePreviewVpc(unittest.TestCase):
    """The platform and preview VPCs must stay disconnected."""

    def test_each_kind_of_connection_is_refused(self):
        for address in (
            "aws_vpc_peering_connection.preview",
            "aws_vpc_peering_connection_accepter.preview",
            "aws_ec2_transit_gateway.hub",
            "aws_ec2_transit_gateway_vpc_attachment.platform",
            "aws_vpn_connection.office",
            "aws_customer_gateway.office",
            "aws_vpc_ipv4_cidr_block_association.extra",
        ):
            plan = good_plan()
            plan["resource_changes"].append(change(address))
            problems = find_violations(plan, "8000")
            self.assertTrue(
                any(address in p and "must stay independent" in p for p in problems), (address, problems)
            )

    def test_cidr_overlapping_the_preview_vpc_is_refused(self):
        plan = replace_after(good_plan(), "aws_vpc.main", cidr_block="10.50.0.0/16")
        problems = find_violations(plan, "8000")
        self.assertTrue(any("overlaps the preview VPC" in p for p in problems), problems)

    def test_a_wider_cidr_containing_the_preview_range_is_refused(self):
        plan = replace_after(good_plan(), "aws_vpc.main", cidr_block="10.0.0.0/8")
        problems = find_violations(plan, "8000")
        self.assertTrue(any("overlaps the preview VPC" in p for p in problems), problems)

    def test_a_route_through_a_peering_connection_is_refused(self):
        plan = good_plan()
        plan["resource_changes"].append(change("aws_route.to_preview", destination_cidr_block="10.50.0.0/16"))
        problems = find_violations(plan, "8000")
        self.assertTrue(any("exactly one route" in p for p in problems), problems)


class AgainstTheRepository(unittest.TestCase):
    def test_backend_port_comes_from_the_real_dockerfile(self):
        self.assertEqual(dockerfile_port(REPO_ROOT), "8000")


if __name__ == "__main__":
    unittest.main()
