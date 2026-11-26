# Platform VPC and networking (I02, #43).
#
# This stack owns the platform VPC (10.40.0.0/16): subnets, Internet Gateway, route
# tables and the platform security groups. It hosts the main backend and its
# PostgreSQL database only.
#
# The live-preview system runs in a separate, independent VPC (10.50.0.0/16) that
# the preview stack (infrastructure/previews/) creates and owns. The two networks
# are deliberately not connected: no peering, no Transit Gateway, no VPN, no shared
# subnets. The backend talks to the preview system only through its HTTPS API
# (API Gateway with IAM/SigV4), so no operation needs private connectivity.
# tests/check_network_plan.py refuses any resource that would connect them.
#
# Design choices:
#   * No managed NAT gateway (about $33 a month). The backend runs in a private application
#     subnet and reaches the Internet (Cognito signing keys, ECR, S3, Secrets Manager, SSM,
#     the preview API) through one small NAT instance in a public subnet (nat.tf).
#   * The isolated private subnets have no route to the Internet at all. They exist for
#     RDS PostgreSQL, which needs no outbound access.
#   * The VPC and subnets cost nothing. Charges start only when something is
#     attached (a public IPv4 address is $0.005 an hour, an ALB, an instance).

data "aws_availability_zones" "available" {
  state = "available"
}

# Managed list of the IP ranges CloudFront uses to reach an origin.
data "aws_ec2_managed_prefix_list" "cloudfront_origin_facing" {
  name = "com.amazonaws.global.cloudfront.origin-facing"
}

resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = {
    Name = "${local.name_prefix}-vpc"
  }
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id

  tags = {
    Name = "${local.name_prefix}-igw"
  }
}

# --- Public subnets: backend host (and a second zone for a future load balancer) ---

resource "aws_subnet" "public" {
  count = 2

  vpc_id                  = aws_vpc.main.id
  cidr_block              = local.public_subnet_cidrs[count.index]
  availability_zone       = var.availability_zones[count.index]
  map_public_ip_on_launch = true

  tags = {
    Name = "${local.name_prefix}-public-${count.index + 1}"
    Tier = "public"
  }

  lifecycle {
    precondition {
      condition     = contains(data.aws_availability_zones.available.names, var.availability_zones[count.index])
      error_message = "${var.availability_zones[count.index]} is not an available Availability Zone in this account."
    }
  }
}

# --- Isolated private subnets: RDS PostgreSQL (needs two Availability Zones) ---

resource "aws_subnet" "private" {
  count = 2

  vpc_id                  = aws_vpc.main.id
  cidr_block              = local.private_subnet_cidrs[count.index]
  availability_zone       = var.availability_zones[count.index]
  map_public_ip_on_launch = false

  tags = {
    Name = "${local.name_prefix}-private-${count.index + 1}"
    Tier = "private-isolated"
  }

  lifecycle {
    precondition {
      condition     = contains(data.aws_availability_zones.available.names, var.availability_zones[count.index])
      error_message = "${var.availability_zones[count.index]} is not an available Availability Zone in this account."
    }
  }
}

# --- Routing ---

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  tags = {
    Name = "${local.name_prefix}-public"
  }
}

resource "aws_route" "public_internet" {
  route_table_id         = aws_route_table.public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.main.id
}

resource "aws_route_table_association" "public" {
  count = 2

  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

# Local VPC traffic only: this table deliberately has no other route.
resource "aws_route_table" "private" {
  vpc_id = aws_vpc.main.id

  tags = {
    Name = "${local.name_prefix}-private-isolated"
  }
}

resource "aws_route_table_association" "private" {
  count = 2

  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private.id
}

# --- Security groups ---

# Adopt the VPC's default security group and remove its allow-all-from-itself rules,
# so nothing can rely on it by accident. Every workload uses an explicit group.
resource "aws_default_security_group" "default" {
  vpc_id = aws_vpc.main.id

  tags = {
    Name = "${local.name_prefix}-default-unused"
  }
}

resource "aws_security_group" "backend" {
  name        = "${local.name_prefix}-backend"
  description = "LiveFolio FastAPI backend host"
  vpc_id      = aws_vpc.main.id

  tags = {
    Name = "${local.name_prefix}-backend"
  }
}

# Only CloudFront may reach the container port (from the Dockerfile). There is no SSH:
# administration uses AWS Systems Manager Session Manager over outbound HTTPS.
resource "aws_vpc_security_group_ingress_rule" "backend_from_cloudfront" {
  security_group_id = aws_security_group.backend.id
  description       = "Backend container port from CloudFront origin-facing network"
  prefix_list_id    = data.aws_ec2_managed_prefix_list.cloudfront_origin_facing.id
  ip_protocol       = "tcp"
  from_port         = var.backend_port
  to_port           = var.backend_port
}

# HTTPS out: Cognito signing keys, ECR, S3, Secrets Manager, SSM, CloudWatch, preview API.
resource "aws_vpc_security_group_egress_rule" "backend_https" {
  security_group_id = aws_security_group.backend.id
  description       = "HTTPS to AWS services and the Internet"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_egress_rule" "backend_to_database" {
  security_group_id            = aws_security_group.backend.id
  description                  = "PostgreSQL to the database group"
  referenced_security_group_id = aws_security_group.database.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_security_group" "database" {
  name        = "${local.name_prefix}-database"
  description = "LiveFolio PostgreSQL database"
  vpc_id      = aws_vpc.main.id

  tags = {
    Name = "${local.name_prefix}-database"
  }
}

# The database accepts PostgreSQL from the backend group only, never from a CIDR range,
# so nothing else in this VPC can connect, whatever is launched into it later.
resource "aws_vpc_security_group_ingress_rule" "database_from_backend" {
  security_group_id            = aws_security_group.database.id
  description                  = "PostgreSQL from the backend group"
  referenced_security_group_id = aws_security_group.backend.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}
