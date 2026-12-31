# EC2 host for the FastAPI backend: one instance running the image from ECR.
#
# Start-up and health design (files in backend-host/):
#   cloud-init   installs Docker, writes the files below, enables two systemd units.
#   livefolio-backend.service
#                runs run-backend.sh: reads the image tag and configuration from SSM
#                Parameter Store, builds DATABASE_URL in memory from the RDS-managed
#                Secrets Manager secret, runs "alembic upgrade head", then starts the
#                container. It retries every 30 s until the image and config exist.
#   livefolio-backend-health.timer
#                every minute calls GET /health on the container port and restarts
#                the service after three failures in a row.
#   CloudWatch   alarm on the EC2 system status check recovers the instance.
#
# The host has no public address and no inbound SSH. The container port accepts only
# CloudFront (network.tf, through the VPC origin in cdn.tf), so the smoke test runs through
# Session Manager on the host itself.

data "aws_ssm_parameter" "al2023_ami" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

resource "aws_cloudwatch_log_group" "backend" {
  name              = "/${local.project}/${var.environment}/${local.workstream}/backend"
  retention_in_days = var.backend_log_retention_days
}

# --- Configuration read by the host at start-up. Nothing here is secret. ---

locals {
  # Parameter Store rejects empty values, so a setting that is not configured is simply
  # absent (the application then treats it as "not configured"). Which keys exist
  # depends only on input variables, so the key set is known at plan time even though
  # some values (the instance ID) are known only after apply.
  backend_environment = merge(
    {
      COGNITO_ISSUER                = "https://${aws_cognito_user_pool.main.endpoint}"
      COGNITO_CLIENT_ID             = aws_cognito_user_pool_client.web.id
      COGNITO_ADMIN_GROUP           = aws_cognito_user_group.admin.name
      COGNITO_ADMIN_SUBJECT         = var.cognito_admin_subject
      DATABASE_SECRET_ARN           = aws_db_instance.main.master_user_secret[0].secret_arn
      RESERVED_PORTFOLIO_SUBDOMAINS = var.reserved_portfolio_subdomains
      MONITORING_AWS_REGION         = var.aws_region
      MONITORING_EC2_INSTANCE_ID    = aws_instance.backend.id
      MONITORING_PLATFORM_LOG_GROUP = aws_cloudwatch_log_group.backend.name
      PORTFOLIO_MEDIA_BUCKET        = aws_s3_bucket.media.bucket
      PROJECT_VIDEO_BUCKET          = aws_s3_bucket.media.bucket
      DEMO_VIDEO_PORTFOLIO_URL      = var.portfolio_domain != "" ? "https://{subdomain}.${var.portfolio_domain}/" : "https://${aws_cloudfront_distribution.portfolios.domain_name}/{subdomain}"
      PUBLISHED_BUCKET              = aws_s3_bucket.published.bucket
      PUBLISHED_DISTRIBUTION_ID     = aws_cloudfront_distribution.portfolios.id
      PUBLISH_WORKER_ENABLED        = "true"
      PORTRAIT_CHECK_REGION         = var.aws_region
      IMAGE_ALT_TEXT_REGION         = var.aws_region
      CHAT_GUARDRAIL_ID             = aws_bedrock_guardrail.chat.guardrail_id
      CHAT_GUARDRAIL_VERSION        = aws_bedrock_guardrail_version.chat.version
      GITHUB_TOKEN_SECRET_PREFIX    = "/livefolio/${var.environment}/platform/github-tokens/"
    },
    var.preview_cluster_name == "" ? {} : { MONITORING_PREVIEW_CLUSTER_NAME = var.preview_cluster_name },
    var.preview_operations_log_group == "" ? {} : { MONITORING_PREVIEW_OPERATIONS_LOG_GROUP = var.preview_operations_log_group },
    var.preview_task_log_group == "" ? {} : { MONITORING_PREVIEW_TASK_LOG_GROUP = var.preview_task_log_group },
    var.preview_build_log_group == "" ? {} : { MONITORING_PREVIEW_BUILD_LOG_GROUP = var.preview_build_log_group },
    var.preview_api_id == "" ? {} : {
      PREVIEW_API_BASE_URL = "https://${var.preview_api_id}.execute-api.${var.aws_region}.amazonaws.com/${var.preview_api_stage}"
      PREVIEW_API_REGION   = var.aws_region
    },
    var.preview_sync_enabled ? { PREVIEW_SYNC_ENABLED = "true" } : {},
  )
}

resource "aws_ssm_parameter" "backend_environment" {
  for_each = local.backend_environment

  name  = "${local.backend_config_path}/env/${each.key}"
  type  = "String"
  value = each.value
}

resource "aws_ssm_parameter" "backend_database" {
  name = "${local.backend_config_path}/database"
  type = "String"
  value = jsonencode({
    host       = aws_db_instance.main.address
    port       = aws_db_instance.main.port
    dbname     = aws_db_instance.main.db_name
    secret_arn = aws_db_instance.main.master_user_secret[0].secret_arn
  })
}

# The deploy script (scripts/deploy-backend.ps1) sets the real tag after pushing an
# image. Terraform never overwrites it.
resource "aws_ssm_parameter" "backend_image_tag" {
  name  = "${local.backend_config_path}/image-tag"
  type  = "String"
  value = "unset"

  lifecycle {
    ignore_changes = [value]
  }
}

# --- The instance ---

locals {
  # Files are read with Windows line endings converted to LF: a CR in a shell script or
  # systemd unit would break it on the host.
  host_files = {
    for name in ["run-backend.sh", "check-health.sh", "render_backend_env.py", "livefolio-backend.service",
    "livefolio-backend-health.service", "livefolio-backend-health.timer", "docker-daemon.json"] :
    name => base64encode(replace(file("${path.module}/backend-host/${name}"), "\r\n", "\n"))
  }

  backend_user_data = templatefile("${path.module}/backend-host/cloud-init.yaml.tftpl", {
    region         = var.aws_region
    config_path    = local.backend_config_path
    log_group      = aws_cloudwatch_log_group.backend.name
    ecr_registry   = split("/", aws_ecr_repository.backend.repository_url)[0]
    ecr_repository = aws_ecr_repository.backend.repository_url
    container_port = var.backend_port
    run_script     = local.host_files["run-backend.sh"]
    health_script  = local.host_files["check-health.sh"]
    render_script  = local.host_files["render_backend_env.py"]
    service_unit   = local.host_files["livefolio-backend.service"]
    health_service = local.host_files["livefolio-backend-health.service"]
    health_timer   = local.host_files["livefolio-backend-health.timer"]
    docker_daemon  = local.host_files["docker-daemon.json"]
  })
}

resource "aws_instance" "backend" {
  ami                    = data.aws_ssm_parameter.al2023_ami.value
  instance_type          = var.backend_instance_type
  subnet_id              = aws_subnet.app[0].id
  vpc_security_group_ids = [aws_security_group.backend.id]
  iam_instance_profile   = aws_iam_instance_profile.backend.name

  # No public address. Inbound arrives only from CloudFront through its VPC origin
  # (cdn.tf); outbound traffic leaves through the NAT instance (nat.tf).
  associate_public_ip_address = false

  user_data                   = local.backend_user_data
  user_data_replace_on_change = true

  # IMDSv2 only. Hop limit 2 lets the container (one Docker bridge hop) obtain the
  # role credentials boto3 needs; a plain GET, as in a request-forgery bug, still fails.
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }

  # Standard credits: the instance throttles when credits run out instead of
  # billing surplus CPU credits.
  credit_specification {
    cpu_credits = "standard"
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.backend_root_volume_gb
    encrypted             = true
    delete_on_termination = true
  }

  tags = {
    Name = "${local.name_prefix}-backend"
  }

  volume_tags = {
    Name = "${local.name_prefix}-backend"
  }

  lifecycle {
    # A newer Amazon Linux image must not replace a running host.
    ignore_changes = [ami]
  }

  # The first boot installs Docker and pulls the image, which needs the NAT route. The
  # role's inline policy is deliberately not listed: it names the distribution, which
  # depends on this instance (through the VPC origin). The service retries until the
  # policy exists.
  depends_on = [
    aws_iam_role_policy_attachment.backend_ssm_core,
    aws_route.app_outbound_via_nat,
    aws_vpc_security_group_egress_rule.nat_https,
  ]
}

# Recover the instance on the hardware that hosts it if the system status check fails.
resource "aws_cloudwatch_metric_alarm" "backend_system_status" {
  alarm_name          = "${local.name_prefix}-backend-system-status"
  alarm_description   = "EC2 system status check failed: recover the backend host"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_System"
  dimensions          = { InstanceId = aws_instance.backend.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 2
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = ["arn:aws:automate:${var.aws_region}:ec2:recover"]
}
