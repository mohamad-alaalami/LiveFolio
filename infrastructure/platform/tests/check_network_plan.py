"""Check that a Terraform plan builds the agreed platform network and nothing else.

Usage:
    terraform show -json tfplan > plan.json
    python infrastructure/platform/tests/check_network_plan.py plan.json [repository-root]

Rules checked (I02, #43):
  * platform VPC 10.40.0.0/16 with DNS support; exactly one Internet Gateway
  * two public subnets (10.40.0.0/24, 10.40.1.0/24) and two isolated private subnets
    (10.40.10.0/24, 10.40.11.0/24), each pair in two distinct Availability Zones,
    public ones assigning public IPs
  * exactly one route (0.0.0.0/0 to the Internet Gateway) on the public route table;
    the private route table has no routes; every subnet is associated with its table
  * the platform VPC is NOT connected to anything else: no VPC peering, Transit Gateway,
    VPN or customer gateway, and its CIDR does not overlap the preview VPC (10.50.0.0/16)
  * no NAT gateway, Elastic IP, VPC endpoint, load balancer, instance, database or other
    billable resource in the plan
  * backend security group: ingress only from CloudFront on the Dockerfile port;
    egress only HTTPS and PostgreSQL to the database group
  * database security group: ingress only PostgreSQL from the backend group, no egress
  * no rule opens anything to 0.0.0.0/0 or ::/0 inbound; the default group has no rules
  * outputs vpc_id, public_subnet_ids, private_subnet_ids exist and point at the right resources

Only the Python standard library is used.
"""

from __future__ import annotations

import ipaddress
import json
import re
import sys
from pathlib import Path
from typing import Any

EXPECTED_VPC_CIDR = "10.40.0.0/16"
PREVIEW_VPC_CIDR = "10.50.0.0/16"
EXPECTED_PUBLIC = ["10.40.0.0/24", "10.40.1.0/24"]
EXPECTED_PRIVATE = ["10.40.10.0/24", "10.40.11.0/24"]
POSTGRES_PORT = 5432
REQUIRED_OUTPUTS = {
    "vpc_id": "aws_vpc.main",
    "public_subnet_ids": "aws_subnet.public",
    "private_subnet_ids": "aws_subnet.private",
}
# Anything that would link this VPC to another network. The two VPCs stay independent.
CONNECTION_TYPES = {
    "aws_vpc_peering_connection", "aws_vpc_peering_connection_accepter",
    "aws_vpc_peering_connection_options", "aws_ec2_transit_gateway",
    "aws_ec2_transit_gateway_vpc_attachment", "aws_ec2_transit_gateway_route",
    "aws_ec2_transit_gateway_route_table", "aws_ec2_transit_gateway_peering_attachment",
    "aws_vpn_connection", "aws_vpn_gateway", "aws_vpn_gateway_attachment",
    "aws_customer_gateway", "aws_dx_gateway", "aws_vpc_endpoint_service",
    "aws_vpc_ipv4_cidr_block_association",
}
BILLABLE_OR_OUT_OF_SCOPE = {
    "aws_nat_gateway", "aws_eip", "aws_eip_association", "aws_vpc_endpoint", "aws_lb", "aws_alb",
    "aws_instance", "aws_db_instance", "aws_rds_cluster", "aws_cloudfront_distribution",
    "aws_flow_log", "aws_network_interface",
}


def _changes(plan: dict[str, Any], resource_type: str) -> list[dict[str, Any]]:
    return [
        c for c in plan.get("resource_changes", [])
        if c.get("type") == resource_type and c.get("mode") == "managed"
    ]


def _after(change: dict[str, Any]) -> dict[str, Any]:
    after = change.get("change", {}).get("after")
    return after if isinstance(after, dict) else {}


def _config_resources(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    resources = plan.get("configuration", {}).get("root_module", {}).get("resources", [])
    return {r.get("address", ""): r for r in resources}


def _refs(resource: dict[str, Any] | None, attribute: str) -> str:
    if not resource:
        return ""
    expression = resource.get("expressions", {}).get(attribute, {})
    return " ".join(expression.get("references", []))


def dockerfile_port(root: Path) -> str | None:
    dockerfile = root / "apps" / "api" / "Dockerfile"
    if not dockerfile.is_file():
        return None
    match = re.search(r"^EXPOSE\s+(\d+)", dockerfile.read_text(encoding="utf-8"), re.MULTILINE)
    return match.group(1) if match else None


def find_violations(plan: dict[str, Any], backend_port: str | None) -> list[str]:
    problems: list[str] = []
    config = _config_resources(plan)

    for change in plan.get("resource_changes", []):
        if change.get("mode") != "managed":
            continue
        if change.get("type") in CONNECTION_TYPES:
            problems.append(
                f"{change.get('address')}: would connect the platform VPC to another network "
                f"({change['type']}); the two VPCs must stay independent"
            )
        elif change.get("type") in BILLABLE_OR_OUT_OF_SCOPE:
            problems.append(f"{change.get('address')}: not allowed in the network plan ({change['type']})")

    # --- VPC and gateway
    vpcs = _changes(plan, "aws_vpc")
    if len(vpcs) != 1:
        return problems + [f"expected exactly one VPC, found {len(vpcs)}"]
    vpc = _after(vpcs[0])
    if vpc.get("cidr_block") != EXPECTED_VPC_CIDR:
        problems.append(f"VPC CIDR is {vpc.get('cidr_block')}, expected {EXPECTED_VPC_CIDR}")
    try:
        if ipaddress.ip_network(vpc.get("cidr_block", "")).overlaps(ipaddress.ip_network(PREVIEW_VPC_CIDR)):
            problems.append(f"VPC CIDR overlaps the preview VPC {PREVIEW_VPC_CIDR}")
    except ValueError:
        problems.append("VPC CIDR is not a valid network")
    if vpc.get("enable_dns_support") is not True or vpc.get("enable_dns_hostnames") is not True:
        problems.append("VPC must enable DNS support and DNS hostnames")
    if len(_changes(plan, "aws_internet_gateway")) != 1:
        problems.append("expected exactly one Internet Gateway")

    # --- subnets
    tiers: dict[str, list[dict[str, Any]]] = {"public": [], "private-isolated": []}
    for change in _changes(plan, "aws_subnet"):
        after = _after(change)
        tier = (after.get("tags") or {}).get("Tier")
        if tier in tiers:
            tiers[tier].append(after)
        else:
            problems.append(f"{change.get('address')}: subnet has no Tier tag of public or private-isolated")
    for tier, expected_cidrs, public_ip in (
        ("public", EXPECTED_PUBLIC, True), ("private-isolated", EXPECTED_PRIVATE, False),
    ):
        subnets = tiers[tier]
        if sorted(s.get("cidr_block", "") for s in subnets) != sorted(expected_cidrs):
            problems.append(f"{tier} subnet CIDRs {sorted(s.get('cidr_block') for s in subnets)} differ from {expected_cidrs}")
        if len({s.get("availability_zone") for s in subnets}) != 2:
            problems.append(f"{tier} subnets must be in two distinct Availability Zones")
        if any(s.get("map_public_ip_on_launch") is not public_ip for s in subnets):
            problems.append(f"{tier} subnets must have map_public_ip_on_launch = {str(public_ip).lower()}")
        for s in subnets:
            try:
                inside = ipaddress.ip_network(s["cidr_block"]).subnet_of(ipaddress.ip_network(EXPECTED_VPC_CIDR))
            except (KeyError, ValueError):
                inside = False
            if not inside:
                problems.append(f"subnet {s.get('cidr_block')} is not inside {EXPECTED_VPC_CIDR}")
    if {s.get("availability_zone") for s in tiers["public"]} != {s.get("availability_zone") for s in tiers["private-isolated"]}:
        problems.append("public and private subnets must use the same two Availability Zones")

    # --- routing
    routes = _changes(plan, "aws_route")
    if len(routes) != 1:
        problems.append(f"expected exactly one route (public Internet), found {len(routes)}")
    else:
        route = _after(routes[0])
        route_config = config.get(routes[0].get("address", ""))
        if route.get("destination_cidr_block") != "0.0.0.0/0":
            problems.append("the only route must be 0.0.0.0/0")
        if "aws_internet_gateway.main" not in _refs(route_config, "gateway_id"):
            problems.append("the default route must go to the Internet Gateway")
        if "aws_route_table.public" not in _refs(route_config, "route_table_id"):
            problems.append("the Internet route must be on the public route table")
    for change in _changes(plan, "aws_route_table"):
        if _after(change).get("route"):
            problems.append(f"{change.get('address')}: define routes with aws_route, not inline")
    for tier, resource, table in (("public", "public", "public"), ("private", "private", "private")):
        association = config.get(f"aws_route_table_association.{resource}")
        if (
            f"aws_subnet.{tier}" not in _refs(association, "subnet_id")
            or f"aws_route_table.{table}" not in _refs(association, "route_table_id")
        ):
            problems.append(f"{tier} subnets must be associated with the {table} route table")

    # --- security groups
    for change in _changes(plan, "aws_security_group") + _changes(plan, "aws_default_security_group"):
        after = _after(change)
        if after.get("ingress") or after.get("egress"):
            problems.append(f"{change.get('address')}: define rules with separate rule resources, not inline")
    ingress = _changes(plan, "aws_vpc_security_group_ingress_rule")
    egress = _changes(plan, "aws_vpc_security_group_egress_rule")
    for change in ingress:
        after = _after(change)
        if after.get("cidr_ipv4") in ("0.0.0.0/0",) or after.get("cidr_ipv6") == "::/0":
            problems.append(f"{change.get('address')}: opens inbound access to the whole Internet")
    if len(ingress) != 2:
        problems.append(f"expected exactly 2 ingress rules, found {len(ingress)}")
    if len(egress) != 2:
        problems.append(f"expected exactly 2 egress rules, found {len(egress)}")

    def rule(kind: str, name: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
        address = f"aws_vpc_security_group_{kind}_rule.{name}"
        found = [c for c in (ingress if kind == "ingress" else egress) if c.get("address") == address]
        return (_after(found[0]) if found else {}), config.get(address)

    rule_after, rule_config = rule("ingress", "backend_from_cloudfront")
    if not rule_after.get("prefix_list_id") and "cloudfront_origin_facing" not in _refs(rule_config, "prefix_list_id"):
        problems.append("backend ingress must come from the CloudFront origin-facing prefix list")
    if backend_port is not None and (str(rule_after.get("from_port")), str(rule_after.get("to_port"))) != (backend_port, backend_port):
        problems.append(f"backend ingress port {rule_after.get('from_port')} differs from the Dockerfile port {backend_port}")
    if "aws_security_group.backend" not in _refs(rule_config, "security_group_id"):
        problems.append("the CloudFront ingress rule must belong to the backend group")

    rule_after, rule_config = rule("ingress", "database_from_backend")
    if (rule_after.get("from_port"), rule_after.get("to_port")) != (POSTGRES_PORT, POSTGRES_PORT):
        problems.append("database ingress must be PostgreSQL (5432) only")
    if "aws_security_group.backend" not in _refs(rule_config, "referenced_security_group_id"):
        problems.append("database ingress must reference the backend group, not a CIDR range")
    if "aws_security_group.database" not in _refs(rule_config, "security_group_id"):
        problems.append("the PostgreSQL ingress rule must belong to the database group")

    rule_after, rule_config = rule("egress", "backend_https")
    if (rule_after.get("from_port"), rule_after.get("to_port"), rule_after.get("cidr_ipv4")) != (443, 443, "0.0.0.0/0"):
        problems.append("backend egress must be HTTPS (443) only")
    rule_after, rule_config = rule("egress", "backend_to_database")
    if (rule_after.get("from_port"), rule_after.get("to_port")) != (POSTGRES_PORT, POSTGRES_PORT):
        problems.append("backend database egress must be PostgreSQL (5432) only")
    if "aws_security_group.database" not in _refs(rule_config, "referenced_security_group_id"):
        problems.append("backend database egress must reference the database group")
    for change in egress:
        if "aws_security_group.database" in _refs(config.get(change.get("address", "")), "security_group_id"):
            problems.append("the database group must have no egress rules")

    # --- outputs
    outputs = plan.get("configuration", {}).get("root_module", {}).get("outputs", {})
    for name, resource in REQUIRED_OUTPUTS.items():
        references = " ".join(outputs.get(name, {}).get("expression", {}).get("references", []))
        if name not in outputs:
            problems.append(f"output {name} is missing")
        elif resource not in references:
            problems.append(f"output {name} must come from {resource}")

    return problems


def main(argv: list[str]) -> int:
    args = argv[1:]
    if not args or len(args) > 2:
        print(__doc__, file=sys.stderr)
        return 2
    root = Path(args[1]) if len(args) == 2 else Path(__file__).resolve().parents[3]
    with open(args[0], encoding="utf-8") as handle:
        plan = json.load(handle)
    problems = find_violations(plan, dockerfile_port(root))
    if problems:
        print("Network plan does not match the agreed design:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("OK: network plan matches the agreed design and stays independent of the preview VPC.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
