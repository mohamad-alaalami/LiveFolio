# Instance role of the backend EC2 host. One role, one credential chain: the FastAPI
# process and the host's start-up scripts both use it (admin.py signs preview API
# calls with it, monitoring.py and media_storage.py use boto3's default chain).
#
# The role carries the platform permissions boundary (iam_boundaries.tf), so even a
# mistake below cannot reach preview resources. Every statement names exact resources
# except the few AWS actions that do not support resource-level permissions; those
# are listed with the reason.

data "aws_iam_policy_document" "backend_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "backend" {
  name                 = "${local.name_prefix}-backend"
  path                 = "/livefolio/platform/"
  description          = "Backend EC2 host: ECR pull, database secret, config, logs, metrics, preview API invoke"
  assume_role_policy   = data.aws_iam_policy_document.backend_assume.json
  permissions_boundary = aws_iam_policy.platform_boundary.arn
}

resource "aws_iam_instance_profile" "backend" {
  name = "${local.name_prefix}-backend"
  path = "/livefolio/platform/"
  role = aws_iam_role.backend.name
}

# Session Manager is the only way to administer the host (no SSH, no inbound rule).
resource "aws_iam_role_policy_attachment" "backend_ssm_core" {
  role       = aws_iam_role.backend.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

locals {
  # execute-api resource ARNs for the preview control API. Empty until the API ID is set.
  preview_api_invoke_arns = var.preview_api_id == "" ? [] : [
    for route in var.preview_api_routes :
    "arn:aws:execute-api:${var.aws_region}:${var.aws_account_id}:${var.preview_api_id}/${var.preview_api_stage}/${route}"
  ]

  backend_config_path = "${local.ssm_prefix}/backend"
}

data "aws_iam_policy_document" "backend" {
  statement {
    sid       = "EcrLogin"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"] # this action does not support resource-level permissions
  }

  statement {
    sid = "EcrPullBackendImage"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer",
    ]
    resources = [aws_ecr_repository.backend.arn]
  }

  statement {
    sid       = "ReadDatabaseSecret"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_db_instance.main.master_user_secret[0].secret_arn]
  }

  statement {
    sid     = "ReadBackendConfiguration"
    actions = ["ssm:GetParameter", "ssm:GetParametersByPath"]
    resources = [
      "arn:aws:ssm:${var.aws_region}:${var.aws_account_id}:parameter${local.backend_config_path}",
      "arn:aws:ssm:${var.aws_region}:${var.aws_account_id}:parameter${local.backend_config_path}/*",
    ]
  }

  statement {
    sid     = "WriteBackendLogs"
    actions = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [
      aws_cloudwatch_log_group.backend.arn,
      "${aws_cloudwatch_log_group.backend.arn}:*",
    ]
  }

  # media_storage.py: PutObject for uploads, GetObject to sign 5-minute download URLs.
  # Only the two key prefixes the code writes; no list, no delete.
  statement {
    sid     = "MediaReadWrite"
    actions = ["s3:GetObject", "s3:PutObject"]
    resources = [
      "${aws_s3_bucket.media.arn}/portfolio-images/*",
      "${aws_s3_bucket.media.arn}/project-videos/*",
    ]
  }

  # static_publisher.py: write, replace and delete the published static files, and list a
  # portfolio prefix to prune its old media. Only under published/.
  statement {
    sid       = "PublishStaticSites"
    actions   = ["s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.published.arn}/published/*"]
  }

  statement {
    sid       = "ListPublishedSites"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.published.arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["published/*"]
    }
  }

  # static_publisher.py: make a changed portfolio visible at once. The portfolio distribution only.
  statement {
    sid       = "InvalidatePublishedSites"
    actions   = ["cloudfront:CreateInvalidation"]
    resources = [aws_cloudfront_distribution.portfolios.arn]
  }

  # monitoring.py (A27): application error events from the platform log group.
  statement {
    sid       = "MonitoringReadPlatformLogs"
    actions   = ["logs:FilterLogEvents"]
    resources = [aws_cloudwatch_log_group.backend.arn, "${aws_cloudwatch_log_group.backend.arn}:*"]
  }

  # monitoring.py and preview_diagnostics.py: read-only access to the preview log groups the
  # admin pages show (variables preview_operations_log_group and preview_task_log_group).
  # CloudWatch stays the source of truth; nothing here can write, delete or create logs.
  dynamic "statement" {
    for_each = length(local.preview_readable_log_groups) > 0 ? [1] : []

    content {
      sid     = "MonitoringReadPreviewLogs"
      actions = ["logs:FilterLogEvents"]
      resources = flatten([
        for group in local.preview_readable_log_groups : [
          "arn:aws:logs:${var.aws_region}:${var.aws_account_id}:log-group:${group}",
          "arn:aws:logs:${var.aws_region}:${var.aws_account_id}:log-group:${group}:*",
        ]
      ])
    }
  }

  # portrait_check.py: the portrait upload is checked for one face and unsuitable content.
  # The image is sent as bytes, so there is no Rekognition resource to name.
  statement {
    sid       = "PortraitCheck"
    actions   = ["rekognition:DetectFaces", "rekognition:DetectModerationLabels"]
    resources = ["*"] # these actions do not support resource-level permissions
  }

  # alt_text.py: Amazon Nova Lite writes suggested alt text for project images.
  statement {
    sid       = "ProjectImageAltText"
    actions   = ["bedrock:InvokeModel"]
    resources = ["arn:aws:bedrock:${var.aws_region}::foundation-model/amazon.nova-lite-v1:0"]
  }

  # chatbot.py: visitor questions and answers go through the chat guardrail (guardrail.tf).
  statement {
    sid       = "ChatGuardrail"
    actions   = ["bedrock:ApplyGuardrail"]
    resources = [aws_bedrock_guardrail.chat.guardrail_arn]
  }

  # github_token.py: the backend stores one GitHub Personal Access Token per portfolio,
  # used by the preview build for private repo cloning and by Lumi for private README reads.
  # One secret per portfolio under /livefolio/<env>/platform/github-tokens/.
  statement {
    sid = "ManageGithubTokenSecrets"
    actions = [
      "secretsmanager:CreateSecret", "secretsmanager:TagResource",
      "secretsmanager:PutSecretValue", "secretsmanager:UpdateSecret",
      "secretsmanager:DescribeSecret", "secretsmanager:DeleteSecret",
    ]
    resources = ["arn:aws:secretsmanager:${var.aws_region}:${var.aws_account_id}:secret:/livefolio/${var.environment}/platform/github-tokens/*"]
  }

  # monitoring.py (A27): EC2 and ECS Container Insights metrics.
  statement {
    sid       = "MonitoringReadMetrics"
    actions   = ["cloudwatch:GetMetricData"]
    resources = ["*"] # this action does not support resource-level permissions
  }

  dynamic "statement" {
    for_each = length(local.preview_api_invoke_arns) > 0 ? [1] : []

    content {
      sid       = "InvokePreviewApi"
      actions   = ["execute-api:Invoke"]
      resources = local.preview_api_invoke_arns
    }
  }
}

resource "aws_iam_role_policy" "backend" {
  name   = "backend-runtime"
  role   = aws_iam_role.backend.id
  policy = data.aws_iam_policy_document.backend.json
}
