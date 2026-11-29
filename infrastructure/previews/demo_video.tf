resource "aws_s3_bucket" "demo_video" {
  bucket = "${local.name}-demo-videos-${data.aws_caller_identity.current.account_id}"
}

resource "aws_s3_bucket_public_access_block" "demo_video" {
  bucket                  = aws_s3_bucket.demo_video.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "demo_video" {
  bucket = aws_s3_bucket.demo_video.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "demo_video" {
  bucket = aws_s3_bucket.demo_video.id
  rule {
    id     = "expire-drafts"
    status = "Enabled"
    filter { prefix = "jobs/" }
    expiration { days = 7 }
    abort_incomplete_multipart_upload { days_after_initiation = 1 }
  }
}

resource "aws_s3_bucket_policy" "demo_video" {
  bucket = aws_s3_bucket.demo_video.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect    = "Deny", Principal = "*", Action = "s3:*",
    Resource  = [aws_s3_bucket.demo_video.arn, "${aws_s3_bucket.demo_video.arn}/*"],
    Condition = { Bool = { "aws:SecureTransport" = "false" } }
  }] })
}

resource "aws_ecr_repository" "demo_video" {
  name                 = "${local.name}-demo-video"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration { scan_on_push = true }
}

variable "demo_video_image_tag" {
  type        = string
  default     = "v1"
  description = "Immutable image tag built from apps/demo-video before filming is enabled."
}

resource "aws_cloudwatch_log_group" "demo_video" {
  name              = "/livefolio/${var.environment}/demo-video"
  retention_in_days = 14
}

resource "aws_iam_role" "demo_video_execution" {
  name               = "${local.name}-video-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

resource "aws_iam_role_policy" "demo_video_execution" {
  role = aws_iam_role.demo_video_execution.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["ecr:GetAuthorizationToken"], Resource = "*" },
    { Effect = "Allow", Action = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"], Resource = aws_ecr_repository.demo_video.arn },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.demo_video.arn}:*" }
  ] })
}

resource "aws_security_group" "demo_video" {
  name   = "${local.name}-demo-video"
  vpc_id = aws_vpc.preview.id
  egress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

# No task role: only short-lived, exact-object URLs reach the trusted Node worker.
resource "aws_ecs_task_definition" "demo_video" {
  family                   = "${local.name}-demo-video"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "1024"
  memory                   = "3072"
  execution_role_arn       = aws_iam_role.demo_video_execution.arn
  container_definitions = jsonencode([{
    name            = "recorder", image = "${aws_ecr_repository.demo_video.repository_url}:${var.demo_video_image_tag}", essential = true,
    linuxParameters = { initProcessEnabled = true },
    logConfiguration = { logDriver = "awslogs", options = {
      awslogs-group = aws_cloudwatch_log_group.demo_video.name, awslogs-region = var.aws_region, awslogs-stream-prefix = "recorder"
    } }
  }])
}

resource "aws_iam_role" "demo_video_worker" {
  name               = "${local.name}-video-worker"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "demo_video_runtime" {
  role       = aws_iam_role.demo_video_worker.name
  policy_arn = aws_iam_policy.preview_runtime_control.arn
}

resource "aws_iam_role_policy" "demo_video_existing" {
  role = aws_iam_role.demo_video_worker.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:Scan"], Resource = aws_dynamodb_table.preview_state.arn },
    { Effect = "Allow", Action = ["ssm:GetParameter"], Resource = aws_ssm_parameter.runtime_policy.arn }
  ] })
}

resource "aws_iam_role_policy" "demo_video_storage" {
  for_each = { control = aws_iam_role.control_api.id, worker = aws_iam_role.demo_video_worker.id }
  role     = each.value
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], Resource = "${aws_s3_bucket.demo_video.arn}/jobs/*" },
    { Effect = "Allow", Action = ["s3:ListBucket"], Resource = aws_s3_bucket.demo_video.arn, Condition = { StringLike = { "s3:prefix" = "jobs/*" } } }
  ] })
}

resource "aws_iam_role_policy" "demo_video_worker" {
  role = aws_iam_role.demo_video_worker.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["polly:SynthesizeSpeech"], Resource = "*" },
    { Effect = "Allow", Action = ["bedrock:InvokeModel"], Resource = [for model in ["amazon.nova-pro-v1:0", "amazon.nova-lite-v1:0"] : "arn:aws:bedrock:us-east-1::foundation-model/${model}"] },
    { Effect = "Allow", Action = ["execute-api:Invoke"], Resource = "${aws_apigatewayv2_api.preview.execution_arn}/dev/GET/v1/demo-videos/*/heartbeat" },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.demo_video.arn}:*" }
  ] })
}

resource "aws_lambda_function" "demo_video" {
  function_name    = "${local.name}-demo-video"
  role             = aws_iam_role.demo_video_worker.arn
  runtime          = "python3.12"
  handler          = "livefolio_preview.demo_video_worker.handler"
  filename         = var.control_api_package_path
  source_code_hash = filebase64sha256(var.control_api_package_path)
  timeout          = 320
  memory_size      = 1024
  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.demo_video.name
  }
  environment {
    variables = {
      DEMO_VIDEO_BUCKET                   = aws_s3_bucket.demo_video.id
      DEMO_VIDEO_API_URL                  = "${aws_apigatewayv2_api.preview.api_endpoint}/dev"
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
}

resource "aws_iam_role" "demo_video_states" {
  name = "${local.name}-video-states"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect    = "Allow", Principal = { Service = "states.amazonaws.com" }, Action = "sts:AssumeRole",
    Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
  }] })
}

resource "aws_iam_role_policy" "demo_video_states" {
  role = aws_iam_role.demo_video_states.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["lambda:InvokeFunction"], Resource = aws_lambda_function.demo_video.arn },
    { Effect = "Allow", Action = ["ecs:RunTask"], Resource = aws_ecs_task_definition.demo_video.arn,
    Condition = { ArnEquals = { "ecs:cluster" = aws_ecs_cluster.previews.arn } } },
    { Effect = "Allow", Action = ["ecs:StopTask", "ecs:DescribeTasks"], Resource = "arn:aws:ecs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:task/${aws_ecs_cluster.previews.name}/*" },
    { Effect = "Allow", Action = ["iam:PassRole"], Resource = aws_iam_role.demo_video_execution.arn,
    Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } } },
    { Effect = "Allow", Action = ["events:PutTargets", "events:PutRule", "events:DescribeRule"],
    Resource = "arn:aws:events:${var.aws_region}:${data.aws_caller_identity.current.account_id}:rule/StepFunctionsGetEventsForECSTaskRule" }
  ] })
}

locals {
  video_catch = [{ ErrorEquals = ["States.ALL"], ResultPath = "$.failure", Next = "Failed" }]
  video_retry = [{ ErrorEquals = ["Lambda.ServiceException", "Lambda.AWSLambdaException", "Lambda.SdkClientException", "Lambda.TooManyRequestsException"], IntervalSeconds = 2, MaxAttempts = 2, BackoffRate = 2 }]
  video_activity = {
    Type  = "Task", Resource = aws_lambda_function.demo_video.arn, ResultPath = "$.activity",
    Retry = local.video_retry, Catch = local.video_catch
  }
}

resource "aws_sfn_state_machine" "demo_video" {
  for_each = toset(["plan", "film"])
  name     = "${local.name}-video-${each.key}"
  role_arn = aws_iam_role.demo_video_states.arn
  type     = "STANDARD"
  # Execution data contains demo credentials; CloudWatch execution logging is off.
  definition = jsonencode({
    StartAt = "Ensure", TimeoutSeconds = 1200,
    States = merge({
      Ensure  = merge(local.video_activity, { Parameters = { "jobId.$" = "$.jobId", action = "ensure" }, Next = each.key == "film" ? "Voice" : "Prepare" }),
      Prepare = merge(local.video_activity, { Parameters = { "jobId.$" = "$.jobId", action = "task" }, Next = "Record" }),
      Record = {
        Type       = "Task", Resource = "arn:aws:states:::ecs:runTask.sync", TimeoutSeconds = 600,
        ResultPath = null, Catch = local.video_catch,
        Parameters = {
          Cluster = aws_ecs_cluster.previews.arn, TaskDefinition = aws_ecs_task_definition.demo_video.arn, LaunchType = "FARGATE",
          NetworkConfiguration = { AwsvpcConfiguration = {
            Subnets = aws_subnet.preview_public[*].id, SecurityGroups = [aws_security_group.demo_video.id], AssignPublicIp = "ENABLED"
          } },
          Overrides = { ContainerOverrides = [{ Name = "recorder", Environment = [
            { Name = "DEMO_MANIFEST_URL", "Value.$" = "$.activity.manifestUrl" },
            { Name = "DEMO_LOGIN", "Value.$" = "States.JsonToString($.login)" }
          ] }] }
        }, Next = "Finish"
      },
      Finish = merge(local.video_activity, { Parameters = { "jobId.$" = "$.jobId", action = each.key == "plan" ? "draft" : "finalize" }, End = true }),
      Failed = { Type = "Task", Resource = aws_lambda_function.demo_video.arn,
      Parameters = { "jobId.$" = "$.jobId", action = "fail" }, Next = "Failure" },
      Failure = { Type = "Fail", Error = "DemoVideoFailed", Cause = "Lumi could not finish this draft." }
      }, each.key == "film" ? {
      Voice = merge(local.video_activity, { Parameters = { "jobId.$" = "$.jobId", action = "voice" }, Next = "Prepare" })
    } : {})
  })
}

resource "aws_iam_role_policy" "demo_video_control" {
  role = aws_iam_role.control_api.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["states:StartExecution"], Resource = [for machine in aws_sfn_state_machine.demo_video : machine.arn] },
    { Effect = "Allow", Action = ["states:DescribeExecution", "states:StopExecution"], Resource = [for machine in aws_sfn_state_machine.demo_video : "${replace(machine.arn, ":stateMachine:", ":execution:")}:*"] }
  ] })
}

output "demo_video_repository_url" { value = aws_ecr_repository.demo_video.repository_url }
