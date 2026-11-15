data "archive_file" "deployment_worker" {
  type        = "zip"
  source_dir  = "${path.module}/../../apps/preview/lambdas"
  excludes    = ["__pycache__"]
  output_path = "${path.module}/.terraform/deployment_worker.zip"
}

data "archive_file" "build_result" {
  type        = "zip"
  source_dir  = "${path.module}/../../apps/preview/lambdas"
  excludes    = ["__pycache__"]
  output_path = "${path.module}/.terraform/build_result.zip"
}

data "archive_file" "ecs_task_state" {
  type        = "zip"
  source_dir  = "${path.module}/../../apps/preview/lambdas"
  excludes    = ["__pycache__"]
  output_path = "${path.module}/.terraform/ecs_task_state.zip"
}

data "archive_file" "runtime_reconciler" {
  type        = "zip"
  source_dir  = "${path.module}/../../apps/preview/lambdas"
  excludes    = ["__pycache__"]
  output_path = "${path.module}/.terraform/runtime_reconciler.zip"
}

data "archive_file" "domain_lifecycle" {
  type        = "zip"
  source_dir  = "${path.module}/../../apps/preview/lambdas"
  excludes    = ["__pycache__"]
  output_path = "${path.module}/.terraform/domain_lifecycle.zip"
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

data "aws_caller_identity" "current" {}

resource "aws_iam_role" "deployment_worker" {
  name               = "${local.name}-deployment-worker"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "deployment_worker" {
  statement {
    sid    = "QueueConsumer"
    effect = "Allow"
    actions = [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes"
    ]
    resources = [aws_sqs_queue.deployment.arn]
  }

  statement {
    sid       = "ReadAndUpdateJob"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem", "dynamodb:PutItem", "dynamodb:DeleteItem"]
    resources = [aws_dynamodb_table.preview_state.arn]
  }

  statement {
    sid       = "StartPreviewBuild"
    effect    = "Allow"
    actions   = ["codebuild:StartBuild", "codebuild:ListBuildsForProject", "codebuild:BatchGetBuilds"]
    resources = [aws_codebuild_project.preview.arn]
  }

  statement {
    sid       = "WriteLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.deployment_worker.arn}:*"]
  }
}

resource "aws_iam_role_policy" "deployment_worker" {
  role   = aws_iam_role.deployment_worker.id
  policy = data.aws_iam_policy_document.deployment_worker.json
}

resource "aws_cloudwatch_log_group" "deployment_worker" {
  name              = "/livefolio/${var.environment}/deployment-worker"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "deployment_worker" {
  function_name    = "${local.name}-deployment-worker"
  role             = aws_iam_role.deployment_worker.arn
  handler          = "deployment_worker.handler"
  runtime          = "python3.12"
  filename         = data.archive_file.deployment_worker.output_path
  source_code_hash = data.archive_file.deployment_worker.output_base64sha256
  timeout          = 30
  memory_size      = 256

  environment {
    variables = {
      PREVIEW_STATE_TABLE     = aws_dynamodb_table.preview_state.name
      CODEBUILD_PROJECT_NAME  = aws_codebuild_project.preview.name
      LIVEFOLIO_STATE_LOCKING = "1"
    }
  }

  depends_on = [aws_cloudwatch_log_group.deployment_worker]
}

resource "aws_lambda_event_source_mapping" "deployment_worker" {
  event_source_arn                   = aws_sqs_queue.deployment.arn
  function_name                      = aws_lambda_function.deployment_worker.arn
  batch_size                         = 1
  maximum_batching_window_in_seconds = 0
  function_response_types            = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = 2
  }
}

resource "aws_iam_role" "build_result" {
  name               = "${local.name}-build-result"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "build_result" {
  statement {
    sid       = "ReadBuildResult"
    effect    = "Allow"
    actions   = ["codebuild:BatchGetBuilds"]
    resources = [aws_codebuild_project.preview.arn]
  }

  statement {
    sid       = "UpdateJob"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"]
    resources = [aws_dynamodb_table.preview_state.arn]
  }

  statement {
    sid       = "WriteLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.build_result.arn}:*"]
  }
}

resource "aws_iam_role_policy" "build_result" {
  role   = aws_iam_role.build_result.id
  policy = data.aws_iam_policy_document.build_result.json
}

resource "aws_cloudwatch_log_group" "build_result" {
  name              = "/livefolio/${var.environment}/build-result"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "build_result" {
  function_name    = "${local.name}-build-result"
  role             = aws_iam_role.build_result.arn
  handler          = "build_result.handler"
  runtime          = "python3.12"
  filename         = data.archive_file.build_result.output_path
  source_code_hash = data.archive_file.build_result.output_base64sha256
  timeout          = 30
  memory_size      = 256

  environment {
    variables = {
      PREVIEW_STATE_TABLE     = aws_dynamodb_table.preview_state.name
      LIVEFOLIO_STATE_LOCKING = "1"
    }
  }

  depends_on = [aws_cloudwatch_log_group.build_result]
}

resource "aws_cloudwatch_event_rule" "build_result" {
  name = "${local.name}-build-result"
  event_pattern = jsonencode({
    source      = ["aws.codebuild"]
    detail-type = ["CodeBuild Build State Change"]
    detail = {
      project-name = [aws_codebuild_project.preview.name]
      build-status = ["SUCCEEDED", "FAILED", "FAULT", "STOPPED", "TIMED_OUT"]
    }
  })
}

resource "aws_cloudwatch_event_target" "build_result" {
  rule = aws_cloudwatch_event_rule.build_result.name
  arn  = aws_lambda_function.build_result.arn
}

resource "aws_lambda_permission" "eventbridge_build_result" {
  statement_id  = "AllowEventBridgeBuildResult"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.build_result.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.build_result.arn
}

resource "aws_iam_role" "ecs_task_state" {
  name               = "${local.name}-ecs-task-state"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "ecs_task_state" {
  statement {
    sid       = "ReadAndUpdateRuntimeState"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem", "dynamodb:PutItem", "dynamodb:DeleteItem"]
    resources = [aws_dynamodb_table.preview_state.arn]
  }

  statement {
    sid    = "ManagePreviewRoutes"
    effect = "Allow"
    actions = [
      "elasticloadbalancing:CreateRule",
      "elasticloadbalancing:DeleteRule",
      "elasticloadbalancing:AddTags"
    ]
    resources = [aws_lb_listener.preview_http.arn, "${replace(aws_lb_listener.preview_http.arn, ":listener/", ":listener-rule/")}/*"]
  }

  statement {
    sid       = "ManagePreviewTargetGroups"
    actions   = ["elasticloadbalancing:DeleteTargetGroup", "elasticloadbalancing:RegisterTargets"]
    resources = ["arn:aws:elasticloadbalancing:${var.aws_region}:${data.aws_caller_identity.current.account_id}:targetgroup/lf-*/*"]
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Workstream"
      values   = ["Previews"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Environment"
      values   = [var.environment]
    }
  }

  statement {
    sid       = "CreatePreviewTargetGroups"
    actions   = ["elasticloadbalancing:CreateTargetGroup", "elasticloadbalancing:AddTags"]
    resources = ["arn:aws:elasticloadbalancing:${var.aws_region}:${data.aws_caller_identity.current.account_id}:targetgroup/lf-*/*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/Workstream"
      values   = ["Previews"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/Environment"
      values   = [var.environment]
    }
    condition {
      test     = "StringEqualsIfExists"
      variable = "aws:ResourceTag/Workstream"
      values   = ["Previews"]
    }
    condition {
      test     = "StringEqualsIfExists"
      variable = "aws:ResourceTag/Environment"
      values   = [var.environment]
    }
  }

  statement {
    sid       = "ReadRouteRecovery"
    actions   = ["elasticloadbalancing:DescribeRules"]
    resources = ["*"] # AWS provides no resource-level scope for this read action.
  }

  statement {
    sid       = "WriteLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.ecs_task_state.arn}:*"]
  }
}

resource "aws_iam_role_policy" "ecs_task_state" {
  role   = aws_iam_role.ecs_task_state.id
  policy = data.aws_iam_policy_document.ecs_task_state.json
}

resource "aws_cloudwatch_log_group" "ecs_task_state" {
  name              = "/livefolio/${var.environment}/ecs-task-state"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "ecs_task_state" {
  function_name    = "${local.name}-ecs-task-state"
  role             = aws_iam_role.ecs_task_state.arn
  handler          = "ecs_task_state.handler"
  runtime          = "python3.12"
  filename         = data.archive_file.ecs_task_state.output_path
  source_code_hash = data.archive_file.ecs_task_state.output_base64sha256
  timeout          = 30
  memory_size      = 256

  environment {
    variables = {
      PREVIEW_STATE_TABLE       = aws_dynamodb_table.preview_state.name
      PREVIEW_HTTP_LISTENER_ARN = aws_lb_listener.preview_http.arn
      PREVIEW_VPC_ID            = aws_vpc.preview.id
      ENVIRONMENT               = var.environment
      LIVEFOLIO_STATE_LOCKING   = "1"
    }
  }

  depends_on = [aws_cloudwatch_log_group.ecs_task_state]
}

resource "aws_cloudwatch_event_rule" "ecs_task_state" {
  name = "${local.name}-ecs-task-state"
  event_pattern = jsonencode({
    source      = ["aws.ecs"]
    detail-type = ["ECS Task State Change"]
    detail = {
      clusterArn = [aws_ecs_cluster.previews.arn]
      lastStatus = ["RUNNING", "STOPPED"]
    }
  })
}

resource "aws_cloudwatch_event_target" "ecs_task_state" {
  rule = aws_cloudwatch_event_rule.ecs_task_state.name
  arn  = aws_lambda_function.ecs_task_state.arn
}

resource "aws_lambda_permission" "eventbridge_ecs_task_state" {
  statement_id  = "AllowEventBridgeEcsTaskState"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.ecs_task_state.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.ecs_task_state.arn
}

resource "aws_iam_role" "runtime_reconciler" {
  name               = "${local.name}-runtime-reconciler"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "runtime_reconciler" {
  statement {
    sid    = "ReconcileRuntimeState"
    effect = "Allow"
    actions = [
      "dynamodb:DeleteItem",
      "dynamodb:PutItem",
      "dynamodb:Scan",
      "dynamodb:UpdateItem"
    ]
    resources = [aws_dynamodb_table.preview_state.arn]
  }

  statement {
    sid       = "ReadRuntimePolicy"
    effect    = "Allow"
    actions   = ["ssm:GetParameter"]
    resources = [aws_ssm_parameter.runtime_policy.arn]
  }

  statement {
    sid       = "StopIdleTasks"
    effect    = "Allow"
    actions   = ["ecs:StopTask", "ecs:DescribeTasks"]
    resources = ["*"]
    condition {
      test     = "ArnEquals"
      variable = "ecs:cluster"
      values   = [aws_ecs_cluster.previews.arn]
    }
  }

  statement {
    sid       = "ReadTargetHealth"
    effect    = "Allow"
    actions   = ["elasticloadbalancing:DescribeTargetHealth"]
    resources = ["*"]
  }

  statement {
    sid       = "WriteLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.runtime_reconciler.arn}:*"]
  }
}

resource "aws_iam_role_policy" "runtime_reconciler" {
  role   = aws_iam_role.runtime_reconciler.id
  policy = data.aws_iam_policy_document.runtime_reconciler.json
}

resource "aws_iam_role_policy" "runtime_route_recovery" {
  role   = aws_iam_role.runtime_reconciler.id
  policy = data.aws_iam_policy_document.ecs_task_state.json
}

resource "aws_cloudwatch_log_group" "runtime_reconciler" {
  name              = "/livefolio/${var.environment}/runtime-reconciler"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "runtime_reconciler" {
  function_name    = "${local.name}-runtime-reconciler"
  role             = aws_iam_role.runtime_reconciler.arn
  handler          = "runtime_reconciler.handler"
  runtime          = "python3.12"
  filename         = data.archive_file.runtime_reconciler.output_path
  source_code_hash = data.archive_file.runtime_reconciler.output_base64sha256
  timeout          = 30
  memory_size      = 256

  environment {
    variables = {
      PREVIEW_STATE_TABLE              = aws_dynamodb_table.preview_state.name
      PREVIEW_ECS_CLUSTER_ARN          = aws_ecs_cluster.previews.arn
      PREVIEW_RUNTIME_POLICY_PARAMETER = aws_ssm_parameter.runtime_policy.name
      PREVIEW_HTTP_LISTENER_ARN        = aws_lb_listener.preview_http.arn
      PREVIEW_VPC_ID                   = aws_vpc.preview.id
      ENVIRONMENT                      = var.environment
      LIVEFOLIO_STATE_LOCKING          = "1"
    }
  }

  depends_on = [aws_cloudwatch_log_group.runtime_reconciler]
}

resource "aws_cloudwatch_event_rule" "runtime_reconciler" {
  name                = "${local.name}-runtime-reconciler"
  schedule_expression = "rate(1 minute)"
}

resource "aws_cloudwatch_event_target" "runtime_reconciler" {
  rule = aws_cloudwatch_event_rule.runtime_reconciler.name
  arn  = aws_lambda_function.runtime_reconciler.arn
}

resource "aws_lambda_permission" "eventbridge_runtime_reconciler" {
  statement_id  = "AllowEventBridgeRuntimeReconciler"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.runtime_reconciler.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.runtime_reconciler.arn
}

resource "aws_iam_role" "domain_lifecycle" {
  name               = "${local.name}-domain-lifecycle"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json

  lifecycle {
    precondition {
      condition     = var.platform_distribution_inventory_confirmed
      error_message = "Run the read-only platform distribution inventory check and explicitly confirm the protection list before planning deployment."
    }
    precondition {
      condition     = alltrue([for arn in var.protected_platform_distribution_arns : startswith(arn, "arn:aws:cloudfront::${data.aws_caller_identity.current.account_id}:distribution/")])
      error_message = "Protected distribution ARNs must belong to the deployment account."
    }
  }
}

data "aws_iam_policy_document" "domain_lifecycle" {
  dynamic "statement" {
    for_each = length(var.protected_platform_distribution_arns) > 0 ? [true] : []
    content {
      sid       = "NeverAccessPlatformDistributions"
      effect    = "Deny"
      actions   = ["cloudfront:*"]
      resources = sort(tolist(var.protected_platform_distribution_arns))
    }
  }
  statement {
    sid       = "RetireProjectSecrets"
    actions   = ["secretsmanager:DeleteSecret", "secretsmanager:DescribeSecret"]
    resources = ["arn:aws:secretsmanager:${var.aws_region}:${data.aws_caller_identity.current.account_id}:secret:/livefolio/${var.environment}/previews/projects/*"]
  }
  statement {
    sid       = "RetireProjectExecutionRoles"
    actions   = ["iam:DeleteRolePolicy", "iam:DeleteRolePermissionsBoundary", "iam:DeleteRole"]
    resources = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/livefolio/${var.environment}/previews/projects/lf-preview-*"]
  }
  statement {
    actions   = ["ecs:ListTasks", "ecs:StopTask"]
    resources = ["*"]
    condition {
      test     = "ArnEquals"
      variable = "ecs:cluster"
      values   = [aws_ecs_cluster.previews.arn]
    }
  }
  statement {
    sid       = "ReadAndUpdateProjectDomains"
    effect    = "Allow"
    actions   = ["dynamodb:Scan", "dynamodb:UpdateItem", "dynamodb:PutItem", "dynamodb:DeleteItem", "dynamodb:GetItem"]
    resources = [aws_dynamodb_table.preview_state.arn]
  }

  statement {
    sid    = "CreateAndDiscoverDistributions"
    effect = "Allow"
    actions = [
      "cloudfront:CreateDistribution"
    ]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/Project"
      values   = ["livefolio"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/Environment"
      values   = [var.environment]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/Workstream"
      values   = ["Previews"]
    }
  }

  statement {
    sid       = "DiscoverDistributions"
    actions   = ["cloudfront:ListDistributions"]
    resources = ["*"]
  }

  statement {
    sid       = "TagNewPreviewDistributions"
    actions   = ["cloudfront:TagResource"]
    resources = ["arn:aws:cloudfront::${data.aws_caller_identity.current.account_id}:distribution/*"]
    condition {
      test     = "StringEqualsIfExists"
      variable = "aws:ResourceTag/Workstream"
      values   = ["Previews"]
    }
    condition {
      test     = "StringEqualsIfExists"
      variable = "aws:ResourceTag/Environment"
      values   = [var.environment]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/Project"
      values   = ["livefolio"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/Environment"
      values   = [var.environment]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/Workstream"
      values   = ["Previews"]
    }
  }

  statement {
    sid    = "ManageLiveFolioDistributions"
    effect = "Allow"
    actions = [
      "cloudfront:DeleteDistribution",
      "cloudfront:GetDistribution",
      "cloudfront:GetDistributionConfig",
      "cloudfront:UpdateDistribution"
    ]
    resources = ["arn:aws:cloudfront::${data.aws_caller_identity.current.account_id}:distribution/*"]
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Project"
      values   = ["livefolio"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Environment"
      values   = [var.environment]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Workstream"
      values   = ["Previews"]
    }
  }

  statement {
    sid       = "PublishCapacityMetric"
    effect    = "Allow"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["LiveFolio/Previews"]
    }
  }

  statement {
    sid       = "WriteLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.domain_lifecycle.arn}:*"]
  }
}

resource "aws_iam_role_policy" "domain_lifecycle" {
  role   = aws_iam_role.domain_lifecycle.id
  policy = data.aws_iam_policy_document.domain_lifecycle.json
}

resource "aws_cloudwatch_log_group" "domain_lifecycle" {
  name              = "/livefolio/${var.environment}/domain-lifecycle"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "domain_lifecycle" {
  function_name    = "${local.name}-domain-lifecycle"
  role             = aws_iam_role.domain_lifecycle.arn
  handler          = "domain_lifecycle.handler"
  runtime          = "python3.12"
  filename         = data.archive_file.domain_lifecycle.output_path
  source_code_hash = data.archive_file.domain_lifecycle.output_base64sha256
  timeout          = 60
  memory_size      = 256

  environment {
    variables = {
      PREVIEW_STATE_TABLE                 = aws_dynamodb_table.preview_state.name
      PREVIEW_ALB_DNS_NAME                = aws_lb.preview.dns_name
      CLOUDFRONT_CACHE_POLICY_ID          = data.aws_cloudfront_cache_policy.caching_disabled.id
      CLOUDFRONT_ORIGIN_REQUEST_POLICY_ID = data.aws_cloudfront_origin_request_policy.all_viewer.id
      DOMAIN_WARN_AT                      = tostring(var.project_domain_warn_at)
      DOMAIN_STOP_AT                      = tostring(var.project_domain_stop_at)
      MAX_DOMAIN_CREATIONS_PER_RUN        = "2"
      ENVIRONMENT                         = var.environment
      PREVIEW_ECS_CLUSTER_ARN             = aws_ecs_cluster.previews.arn
      PREVIEW_TASK_FAMILY_PREFIX          = local.name
      LIVEFOLIO_STATE_LOCKING             = "1"
    }
  }

  depends_on = [aws_cloudwatch_log_group.domain_lifecycle]
}

resource "aws_cloudwatch_event_rule" "domain_lifecycle" {
  name                = "${local.name}-domain-lifecycle"
  schedule_expression = "rate(1 minute)"
}

resource "aws_cloudwatch_event_target" "domain_lifecycle" {
  rule = aws_cloudwatch_event_rule.domain_lifecycle.name
  arn  = aws_lambda_function.domain_lifecycle.arn
}

resource "aws_lambda_permission" "eventbridge_domain_lifecycle" {
  statement_id  = "AllowEventBridgeDomainLifecycle"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.domain_lifecycle.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.domain_lifecycle.arn
}

resource "aws_cloudwatch_metric_alarm" "project_domain_capacity" {
  alarm_name          = "${local.name}-project-domain-capacity"
  alarm_description   = "LiveFolio project domains are approaching the reviewed CloudFront application ceiling."
  namespace           = "LiveFolio/Previews"
  metric_name         = "ProjectDomainCount"
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = var.project_domain_warn_at
  treat_missing_data  = "notBreaching"
}
