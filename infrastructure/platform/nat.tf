# Private application subnets and a NAT instance for their outbound traffic.
#
# The backend runs in a private application subnet with no public address. CloudFront
# reaches it through a VPC origin (cdn.tf); it reaches the Internet (Cognito signing keys,
# the preview API Gateway, ECR, S3, Secrets Manager, SSM, CloudWatch) through one small
# NAT instance in a public subnet. This replaces a managed NAT gateway (about $33 a month
# plus data processing) with a t4g.nano.
#
# Three kinds of subnet now exist, and only the first two can reach the Internet:
#   public            10.40.0.0/24  10.40.1.0/24    route to the Internet gateway (NAT instance)
#   private-app       10.40.20.0/24 10.40.21.0/24   default route to the NAT instance
#   private-isolated  10.40.10.0/24 10.40.11.0/24   local traffic only: RDS. NOT touched here.
#
# The database subnets keep their own route table without a default route, and the database
# security group has no outbound rules, so the database has no way to reach the Internet.
# tests/check_backend_plan.py refuses a plan that routes the isolated subnets anywhere.
#
# Trade-off: a single instance is a single point of failure for outbound traffic. Alarms
# notify (automatic recovery is deferred), and inbound site traffic is unaffected while it is down (only the
# backend's calls to AWS, Cognito and the preview API stop).

data "aws_ssm_parameter" "al2023_arm64_ami" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

resource "aws_subnet" "app" {
  count = 2

  vpc_id                  = aws_vpc.main.id
  cidr_block              = local.app_subnet_cidrs[count.index]
  availability_zone       = var.availability_zones[count.index]
  map_public_ip_on_launch = false

  tags = {
    Name = "${local.name_prefix}-app-${count.index + 1}"
    Tier = "private-app"
  }
}

resource "aws_route_table" "app" {
  vpc_id = aws_vpc.main.id

  tags = {
    Name = "${local.name_prefix}-private-app"
  }
}

resource "aws_route" "app_outbound_via_nat" {
  route_table_id         = aws_route_table.app.id
  destination_cidr_block = "0.0.0.0/0"
  network_interface_id   = aws_instance.nat.primary_network_interface_id
}

resource "aws_route_table_association" "app" {
  count = 2

  subnet_id      = aws_subnet.app[count.index].id
  route_table_id = aws_route_table.app.id
}

# --- NAT instance security group: HTTPS from the backend group, HTTPS out. Nothing else. ---

resource "aws_security_group" "nat" {
  name        = "${local.name_prefix}-nat"
  description = "LiveFolio NAT instance: HTTPS forwarding for the backend"
  vpc_id      = aws_vpc.main.id

  tags = {
    Name = "${local.name_prefix}-nat"
  }
}

resource "aws_vpc_security_group_ingress_rule" "nat_from_backend" {
  security_group_id            = aws_security_group.nat.id
  description                  = "HTTPS from the backend group, to be forwarded"
  referenced_security_group_id = aws_security_group.backend.id
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}

resource "aws_vpc_security_group_egress_rule" "nat_https" {
  security_group_id = aws_security_group.nat.id
  description       = "HTTPS to the Internet (forwarded traffic and the instance own updates and Session Manager)"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

# --- Instance role: Session Manager only (no SSH). Carries the platform boundary. ---

data "aws_iam_policy_document" "nat_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "nat" {
  name                 = "${local.name_prefix}-nat"
  path                 = "/livefolio/platform/"
  description          = "NAT instance: Session Manager access only"
  assume_role_policy   = data.aws_iam_policy_document.nat_assume.json
  permissions_boundary = aws_iam_policy.platform_boundary.arn
}

resource "aws_iam_role_policy_attachment" "nat_ssm_core" {
  role       = aws_iam_role.nat.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "nat" {
  name = "${local.name_prefix}-nat"
  path = "/livefolio/platform/"
  role = aws_iam_role.nat.name
}

# --- The instance ---

resource "aws_eip" "nat" {
  domain   = "vpc"
  instance = aws_instance.nat.id

  tags = {
    Name = "${local.name_prefix}-nat"
  }
}

resource "aws_instance" "nat" {
  ami                    = data.aws_ssm_parameter.al2023_arm64_ami.value
  instance_type          = var.nat_instance_type
  subnet_id              = aws_subnet.public[0].id
  vpc_security_group_ids = [aws_security_group.nat.id]
  iam_instance_profile   = aws_iam_instance_profile.nat.name

  # The instance forwards packets that are not addressed to it, so the check that
  # drops them must be off. This is the one reason it needs a security group that
  # accepts traffic only from the backend group.
  source_dest_check = false

  # An address at launch so the first package install can reach the Internet; the
  # Elastic IP above replaces it.
  associate_public_ip_address = true

  user_data = templatefile("${path.module}/nat-host/cloud-init.yaml.tftpl", {
    app_cidrs  = join(" ", local.app_subnet_cidrs)
    nat_script = local.nat_files["nat-setup.sh"]
    nat_unit   = local.nat_files["livefolio-nat.service"]
  })
  user_data_replace_on_change = true

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  credit_specification {
    cpu_credits = "standard"
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = 8
    encrypted             = true
    delete_on_termination = true
  }

  tags = {
    Name = "${local.name_prefix}-nat"
  }

  volume_tags = {
    Name = "${local.name_prefix}-nat"
  }

  lifecycle {
    ignore_changes = [ami]
  }

  depends_on = [aws_iam_role_policy_attachment.nat_ssm_core]
}

locals {
  nat_files = {
    for name in ["nat-setup.sh", "livefolio-nat.service"] :
    name => base64encode(replace(file("${path.module}/nat-host/${name}"), "\r\n", "\n"))
  }
}

# --- Monitoring and recovery. Both actions are free; each alarm is $0.10 a month. ---

resource "aws_cloudwatch_metric_alarm" "nat_system_status" {
  alarm_name          = "${local.name_prefix}-nat-system-status"
  alarm_description   = "NAT instance hardware check failed (notification only: automatic recovery is deferred)"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_System"
  dimensions          = { InstanceId = aws_instance.nat.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 2
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "nat_instance_status" {
  alarm_name          = "${local.name_prefix}-nat-instance-status"
  alarm_description   = "NAT instance operating-system check failed: outbound traffic from the backend is down (notification only: automatic reboot is deferred)"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_Instance"
  dimensions          = { InstanceId = aws_instance.nat.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "nat_cpu_credits" {
  alarm_name          = "${local.name_prefix}-nat-cpu-credits"
  alarm_description   = "NAT instance CPU credits nearly exhausted: forwarding will slow down. Use a larger nat_instance_type."
  namespace           = "AWS/EC2"
  metric_name         = "CPUCreditBalance"
  dimensions          = { InstanceId = aws_instance.nat.id }
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 3
  threshold           = 10
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}
