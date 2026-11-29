variable "control_api_package_path" {
  description = "Locally built Linux/Python 3.12 deployment zip, including dependencies."
  type        = string
}

locals {
  control_routes = toset([
    "GET /v1/demo-videos/configuration", "POST /v1/demo-videos/plans", "POST /v1/demo-videos/films",
    "GET /v1/demo-videos/{jobId}", "DELETE /v1/demo-videos/{jobId}", "GET /v1/demo-videos/{jobId}/heartbeat",
    "PUT /v1/projects/{projectId}/secrets",
    "POST /v1/projects/{projectId}/redeploy",
    "POST /v1/projects/{projectId}/secrets/retention",
    "POST /v1/deployments", "GET /v1/deployments/{jobId}",
    "POST /v1/portfolio-visits", "PUT /v1/visitor-sessions/heartbeat",
    "DELETE /v1/portfolios/{portfolioId}/visitor-sessions/{sessionId}",
    "POST /v1/previews/start", "GET /v1/previews/{projectId}",
    "GET /v1/project-domains/{projectId}", "POST /v1/project-domains/{projectId}/retire",
    "GET /v1/runtime-policy", "PUT /v1/runtime-policy", "POST /v1/previews/stop"
  ])
}

resource "aws_iam_role" "control_api" {
  name               = "${local.name}-control-api"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_cloudwatch_log_group" "control_api" {
  name              = "/livefolio/${var.environment}/control-api"
  retention_in_days = var.log_retention_days
}

resource "aws_iam_role_policy" "control_api" {
  role = aws_iam_role.control_api.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:Scan"], Resource = aws_dynamodb_table.preview_state.arn },
    { Effect = "Allow", Action = ["sqs:SendMessage"], Resource = aws_sqs_queue.deployment.arn },
    { Effect = "Allow", Action = ["ssm:GetParameter", "ssm:PutParameter"], Resource = aws_ssm_parameter.runtime_policy.arn },
    { Effect = "Allow", Action = ["secretsmanager:CreateSecret", "secretsmanager:PutSecretValue", "secretsmanager:TagResource", "secretsmanager:DescribeSecret", "secretsmanager:UpdateSecretVersionStage"], Resource = "arn:aws:secretsmanager:${var.aws_region}:${data.aws_caller_identity.current.account_id}:secret:/livefolio/${var.environment}/previews/projects/*" },
    { Effect = "Allow", Action = ["iam:GetRole", "iam:PutRolePolicy", "iam:TagRole"], Resource = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/livefolio/${var.environment}/previews/projects/lf-preview-*" },
    { Effect = "Allow", Action = ["iam:CreateRole"], Resource = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/livefolio/${var.environment}/previews/projects/lf-preview-*", Condition = { StringEquals = { "iam:PermissionsBoundary" = aws_iam_policy.project_execution_boundary.arn } } },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.control_api.arn}:*" }
  ] })
}

resource "aws_iam_role_policy_attachment" "control_runtime" {
  role       = aws_iam_role.control_api.name
  policy_arn = aws_iam_policy.preview_runtime_control.arn
}

resource "aws_lambda_function" "control_api" {
  function_name    = "${local.name}-control-api"
  role             = aws_iam_role.control_api.arn
  runtime          = "python3.12"
  handler          = "livefolio_preview.lambda_handler.handler"
  filename         = var.control_api_package_path
  source_code_hash = filebase64sha256(var.control_api_package_path)
  timeout          = 29
  memory_size      = 512
  environment {
    variables = {
      DEMO_VIDEO_BUCKET                   = aws_s3_bucket.demo_video.id
      DEMO_VIDEO_PLAN_ARN                 = aws_sfn_state_machine.demo_video["plan"].arn
      DEMO_VIDEO_FILM_ARN                 = aws_sfn_state_machine.demo_video["film"].arn
      LIVEFOLIO_PREVIEW_BACKEND           = "aws"
      LIVEFOLIO_PREVIEW_TABLE             = aws_dynamodb_table.preview_state.name
      LIVEFOLIO_DEPLOYMENT_QUEUE_URL      = aws_sqs_queue.deployment.id
      LIVEFOLIO_RUNTIME_POLICY_PARAMETER  = aws_ssm_parameter.runtime_policy.name
      LIVEFOLIO_ECS_CLUSTER_ARN           = aws_ecs_cluster.previews.arn
      LIVEFOLIO_PUBLIC_SUBNET_IDS         = join(",", aws_subnet.preview_public[*].id)
      LIVEFOLIO_PREVIEW_SECURITY_GROUP_ID = aws_security_group.preview_tasks.id
      LIVEFOLIO_TASK_EXECUTION_ROLE_ARN   = aws_iam_role.preview_task_execution.arn
      LIVEFOLIO_TASK_ROLE_ARN             = aws_iam_role.preview_task.arn
      LIVEFOLIO_TASK_LOG_GROUP            = aws_cloudwatch_log_group.preview_tasks.name
      LIVEFOLIO_ENVIRONMENT               = var.environment
      LIVEFOLIO_STATE_LOCKING             = "1"
      LIVEFOLIO_ACCOUNT_ID                = data.aws_caller_identity.current.account_id
      LIVEFOLIO_EXECUTION_POLICY          = data.aws_iam_policy_document.preview_task_execution.json
      LIVEFOLIO_EXECUTION_BOUNDARY        = aws_iam_policy.project_execution_boundary.arn
      LIVEFOLIO_FARGATE_CPU               = tostring(var.fargate_cpu)
      LIVEFOLIO_FARGATE_MEMORY            = tostring(var.fargate_memory)
      LIVEFOLIO_TASK_FAMILY_PREFIX        = local.name
    }
  }
  depends_on = [aws_cloudwatch_log_group.control_api, aws_iam_role_policy.control_api]
}

resource "aws_apigatewayv2_api" "preview" {
  name          = "${local.name}-control"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_stage" "dev" {
  api_id      = aws_apigatewayv2_api.preview.id
  name        = "dev"
  auto_deploy = true
}

resource "aws_apigatewayv2_integration" "control" {
  api_id                 = aws_apigatewayv2_api.preview.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.control_api.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "control" {
  for_each           = local.control_routes
  api_id             = aws_apigatewayv2_api.preview.id
  route_key          = each.value
  authorization_type = "AWS_IAM"
  target             = "integrations/${aws_apigatewayv2_integration.control.id}"
}

resource "aws_lambda_permission" "control_gateway" {
  statement_id  = "PreviewGatewayOnly"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.control_api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.preview.execution_arn}/dev/*/v1/*"
}

output "preview_api_endpoint" {
  value = "${aws_apigatewayv2_api.preview.api_endpoint}/dev"
}

output "preview_api_id" {
  value = aws_apigatewayv2_api.preview.id
}

output "preview_api_stage" {
  value = aws_apigatewayv2_stage.dev.name
}

output "backend_invocation_policy" {
  description = "Attach to the single platform backend instance role after authorization."
  value = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect   = "Allow", Action = "execute-api:Invoke",
    Resource = [for route in local.control_routes : "${aws_apigatewayv2_api.preview.execution_arn}/dev/${split(" ", route)[0]}${replace(split(" ", route)[1], "/\\{[^}]+\\}/", "*")}"]
  }] })
}
